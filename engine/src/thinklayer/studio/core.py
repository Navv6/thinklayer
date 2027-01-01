"""Studio의 업무 규칙. 웹 서버와 이후의 Business MCP가 함께 쓴다."""

import hashlib
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from ..redact import redact
from ..store import Store, StoreError

NEXT = {
    "simulation": {
        "review": ("proposal", "lost", "stopped"), "proposal": ("agreed", "lost", "stopped"),
        "agreed": ("develop", "lost", "stopped"), "develop": ("verify", "stopped"),
        "verify": ("deliver", "develop", "stopped"), "deliver": ("develop", "stopped"), "accepted": ("retro",),
    },
    "internal": {"plan": ("develop", "stopped"), "develop": ("verify", "stopped"),
                 "verify": ("done", "develop", "stopped")},
}
CLOSED = ("done", "accepted", "retro", "lost", "stopped")
PASSED = ("done", "accepted", "retro")
DEFAULTS = {"simulation_enabled": False, "hint_dismissed": False, "monthly_target_krw": None, "budget_krw": None,
            "timezone": "Asia/Seoul"}


class In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


Text = Field(min_length=1, max_length=20_000)
Hours = Field(default=None, ge=0, le=10_000)
Won = Field(default=None, ge=0, le=10**12)


class Requirement(In):
    title: str = Text
    body: str = ""
    scope: Literal["in", "out"] = "in"
    acceptance: str = ""
    required: bool = True
    source_message_id: int | None = None


class Task(In):
    title: str = Text
    priority: Literal["high", "normal", "low"] = "normal"
    est_hours: float | None = Hours
    due_date: date | None = None
    assignee: str = "나"
    status: Literal["todo", "doing", "blocked", "done"] = "todo"
    blocked_reason: str = ""
    depends_on: int | None = None
    requirement_id: int | None = None


class Session(In):
    agent: str = Text
    started_at: AwareDatetime
    ended_at: AwareDatetime
    wait_minutes: int = Field(0, ge=0)
    result: Literal["done", "interrupted", "handed_off", "failed"] = "done"
    checkpoint: str = ""
    note: str = ""
    reference: str = ""
    task_id: int | None = None


class Intervention(In):
    kind: Literal["approval", "question", "recovery"]
    happened_at: AwareDatetime
    minutes: int = Field(ge=0, le=1440)
    note: str = ""


class Decision(In):
    title: str = Text
    options: str = ""
    choice: str = Text
    reason: str = Text
    requirement_id: int | None = None


Receipt = Literal["unknown", "tax_invoice", "card", "cash", "foreign", "none"]


class Cost(In):
    category: Literal["subscription", "metered", "infra", "other"]
    basis: Literal["actual", "estimate"]
    amount_krw: int | None = Won
    currency: str = "KRW"
    amount_original: float | None = Field(None, ge=0)
    fx_rate: float | None = Field(None, gt=0)
    fx_date: date | None = None
    incurred_on: date
    evidence: str = ""
    note: str = ""
    vendor: str = ""
    receipt: Receipt = "unknown"
    vat_krw: int | None = Won


class FixedCost(In):
    name: str = Text
    vendor: str = ""
    category: Literal["subscription", "infra", "other"]
    amount_krw: int = Field(ge=0, le=10**12)
    varies: bool = False
    pay_day: int = Field(ge=1, le=31)
    start_month: date
    end_month: date | None = None
    receipt: Receipt = "unknown"
    vat_krw: int | None = Won
    note: str = ""


class Test(In):
    title: str = Text
    requirement_id: int | None = None
    procedure: str = ""
    expected: str = ""
    required: bool = True


class Change(In):
    title: str = Text
    body: str = ""
    delta_krw: int = Field(0, ge=-(10**12), le=10**12)
    delta_hours: float = Field(0, ge=-10_000, le=10_000)
    delta_days: int = Field(0, ge=-3650, le=3650)
    source_message_id: int | None = None
    expires_at: AwareDatetime | None = None


class TestResult(In):
    result: Literal["pass", "fail"]
    actual: str = ""
    evidence: str = ""
    reviewer: str = Text


class Artifact(In):
    name: str = Text
    kind: Literal["csv", "reference"]
    content: str = Field(min_length=1, max_length=2_000_000)
    note: str = ""


# 종류: (입력 모델, 표 이름, 수정 가능)
KINDS: dict[str, tuple[type[In], str, bool]] = {
    "requirements": (Requirement, "requirements", True), "tasks": (Task, "tasks", True),
    "sessions": (Session, "sessions", False), "interventions": (Intervention, "interventions", False),
    "decisions": (Decision, "decisions", False), "costs": (Cost, "costs", True), "tests": (Test, "tests", True),
    "changes": (Change, "changes", False),
}
AFTER_CLOSE = ("costs", "interventions")  # 끝난 실행에도 사후 비용은 적을 수 있다


class NewProject(In):
    title: str = Text
    goal: str = ""
    kind: Literal["internal", "simulation", "live"] = "internal"
    target_hours: float | None = Hours
    budget_krw: int | None = Won
    env: Literal["manual", "A", "B", "C"] = "manual"
    conditions: dict[str, str] = {}
    customer_mode: Literal["none", "scenario"] = "none"
    scenario_key: str | None = None
    persona: str = "general"
    seed: int = Field(1, ge=1, le=10**9)
    contract_krw: int | None = Won
    cap_hours: float | None = Hours
    duration_days: int | None = Field(None, ge=1, le=3650)
    source: str = ""


class ProjectPatch(In):
    title: str | None = Field(None, min_length=1, max_length=20_000)
    goal: str | None = None
    engine_key: str | None = None  # 연결한 ThinkLayer 프로젝트


class RunPatch(In):
    label: str | None = Field(None, min_length=1, max_length=200)
    contract_krw: int | None = Won
    budget_krw: int | None = Won
    target_hours: float | None = Hours
    cap_hours: float | None = Hours
    duration_days: int | None = Field(None, ge=1, le=3650)
    baseline_run_id: int | None = None
    representative: Literal[True] | None = None
    conditions: dict[str, str] | None = None
    retro: dict[str, str] | None = None


class Replicate(In):
    label: str = Text
    env: Literal["manual", "A", "B", "C"]
    conditions: dict[str, str] = {}
    compare_to_source: bool = True


class TimeEntry(In):
    run_id: int | None = None
    category: Literal["sales", "meeting", "build", "review", "rework", "delivery", "support", "operations"]
    started_at: AwareDatetime
    ended_at: AwareDatetime
    note: str = ""
    reason: str = Text


class Block(In):
    dow: int | None = Field(None, ge=0, le=6)
    on_date: date | None = None
    start_min: int = Field(ge=0, le=1439)
    end_min: int = Field(ge=1, le=1440)
    kind: Literal["available", "work", "sleep", "exercise", "personal"]


class SettingsPatch(In):
    simulation_enabled: bool | None = None
    hint_dismissed: bool | None = None
    monthly_target_krw: int | None = Won
    budget_krw: int | None = Won


def _db(v: Any) -> Any:
    return Jsonb(v) if isinstance(v, dict) else v


class Studio:
    def __init__(self, url: str, workspace: str, actor: str):
        self.url, self.workspace, self.actor = url, workspace, actor

    def ensure_workspace(self) -> None:
        with self.tx() as cur:
            cur.execute("INSERT INTO public.workspaces (key, name, kind) VALUES (%s, %s, 'internal') ON CONFLICT DO NOTHING",
                        [self.workspace, self.workspace])
            row = cur.execute("SELECT kind FROM public.workspaces WHERE key = %s", [self.workspace]).fetchone()
            if row["kind"] != "internal":
                raise StoreError("INVALID", "Studio는 내부(internal) 작업 공간에서만 실행합니다.")

    @contextmanager
    def tx(self) -> Iterator[psycopg.Cursor]:
        try:
            with psycopg.connect(self.url, row_factory=dict_row) as conn, conn.cursor() as cur:
                yield cur
        except psycopg.errors.ExclusionViolation as e:
            raise StoreError("CONFLICT", "이미 기록된 시간이나 실행 중인 타이머와 겹칩니다.") from e
        except psycopg.errors.UniqueViolation as e:
            raise StoreError("CONFLICT", "이미 처리되었습니다. 화면을 새로고침하세요.") from e
        except psycopg.errors.ForeignKeyViolation as e:
            raise StoreError("NOT_FOUND", "연결할 기록이 없습니다.") from e
        except (psycopg.errors.CheckViolation, psycopg.errors.DataError) as e:
            raise StoreError("INVALID", "입력값이 규칙에 맞지 않습니다. 빈칸과 숫자, 시작·종료 순서를 확인하세요.") from e

    # --- 공통 ---

    def audit(self, cur, run_id, entity, entity_id, action, title="", before=None, after=None, reason="") -> None:
        cur.execute("INSERT INTO studio.audit_log (run_id, entity, entity_id, action, title, before, after, reason) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                    [run_id, entity, entity_id, action, title, _db(jsonable(before)), _db(jsonable(after)), redact(reason)])

    def ws(self, cur) -> int:
        return cur.execute("SELECT id FROM public.workspaces WHERE key = %s", [self.workspace]).fetchone()["id"]

    def settings(self, cur) -> dict:
        return {**DEFAULTS, **cur.execute("SELECT data FROM studio.settings").fetchone()["data"]}

    def run(self, cur, run_id: int, lock: bool = True) -> dict:
        row = cur.execute(
            "SELECT r.*, p.kind, p.title AS project_title, p.goal FROM studio.runs r JOIN studio.projects p "
            "ON p.id = r.project_id WHERE r.id = %s" + (" FOR UPDATE OF r" if lock else ""), [run_id]).fetchone()
        if not row:
            raise StoreError("NOT_FOUND", f"실행 {run_id}이 없습니다.")
        return row

    def editable(self, cur, run_id: int, closed_ok: bool = False) -> dict:
        """기록을 바꾸기 전에 확인한다. 실험을 끄면 모의 외주는 읽기 전용이다."""
        run = self.run(cur, run_id)
        if run["is_demo"]:
            raise StoreError("FORBIDDEN", "데모는 읽기 전용입니다.")
        if run["kind"] == "simulation" and not self.settings(cur)["simulation_enabled"]:
            raise StoreError("FORBIDDEN", "모의 외주 실험이 꺼져 있어 읽기만 할 수 있습니다.")
        if run["paused"]:
            raise StoreError("FORBIDDEN", "일시정지된 실행입니다. 재개한 뒤 진행하세요.")
        if run["status"] in CLOSED and not closed_ok:
            raise StoreError("CONFLICT", "끝난 실행은 바꿀 수 없습니다. 재실험을 만드세요.")
        return run

    def _insert(self, cur, table: str, values: dict) -> dict:
        cols = ", ".join(values)
        return cur.execute(f"INSERT INTO studio.{table} ({cols}) VALUES ({', '.join(['%s'] * len(values))}) RETURNING *",
                           [_db(v) for v in values.values()]).fetchone()

    def _update(self, cur, table: str, row_id: int, values: dict) -> dict:
        return cur.execute(f"UPDATE studio.{table} SET {', '.join(f'{k} = %s' for k in values)} WHERE id = %s RETURNING *",
                           [*[_db(v) for v in values.values()], row_id]).fetchone()

    def _own(self, cur, run_id: int, values: dict) -> None:
        """다른 실행의 기록을 연결하지 못하게 한다."""
        for field, table in (("requirement_id", "requirements"), ("task_id", "tasks"), ("depends_on", "tasks"),
                             ("source_message_id", "messages")):
            if values.get(field) is not None and not cur.execute(
                    f"SELECT 1 FROM studio.{table} WHERE id = %s AND run_id = %s", [values[field], run_id]).fetchone():
                raise StoreError("NOT_FOUND", "이 실행에 없는 기록은 연결할 수 없습니다.")

    # --- 프로젝트와 실행 ---

    def create_project(self, p: NewProject) -> dict:
        if p.kind == "live":
            raise StoreError("FORBIDDEN", "실제 외주는 아직 열지 않았습니다.")
        with self.tx() as cur:
            sim_on = self.settings(cur)["simulation_enabled"]
            values = p.model_dump(include={"target_hours", "budget_krw", "env", "conditions", "contract_krw", "cap_hours",
                                           "duration_days", "source"})
            if p.kind == "internal":
                if p.customer_mode != "none" or p.scenario_key or p.contract_krw is not None:
                    raise StoreError("INVALID", "일반 프로젝트에는 가상 고객과 계약 금액을 넣지 않습니다.")
                values |= {"status": "plan"}
            else:
                if not sim_on:
                    raise StoreError("FORBIDDEN", "설정에서 '모의 외주 실험'을 먼저 켜세요.")
                values |= {"status": "review", "customer_mode": p.customer_mode}
                if p.customer_mode == "scenario":
                    values |= self._scenario(p.scenario_key, p.persona, p.seed, values)
            ws = cur.execute("SELECT id FROM public.workspaces WHERE key = %s", [self.workspace]).fetchone()["id"]
            project = self._insert(cur, "projects", {"workspace_id": ws, "title": redact(p.title), "goal": redact(p.goal),
                                                     "kind": p.kind})
            run = self._insert(cur, "runs", {**values, "project_id": project["id"], "label": "실행 1",
                                             "task_key": values.get("scenario_key") or f"project-{project['id']}"})
            if run["scenario_key"]:
                run["prior_exposure"] = bool(cur.execute(
                    "UPDATE studio.runs SET prior_exposure = true WHERE id = %s AND EXISTS (SELECT 1 FROM studio.runs o "
                    "WHERE o.task_key = %s AND o.id <> %s AND NOT o.is_demo) RETURNING id",
                    [run["id"], run["task_key"], run["id"]]).fetchone())
            self.audit(cur, run["id"], "run", run["id"], "create", p.title)
            return {"project_id": project["id"], "run_id": run["id"]}

    def _project(self, cur, project_id: int) -> dict:
        row = cur.execute("SELECT p.* FROM studio.projects p JOIN public.workspaces w ON w.id = p.workspace_id "
                          "WHERE p.id = %s AND w.key = %s FOR UPDATE OF p", [project_id, self.workspace]).fetchone()
        if not row:
            raise StoreError("NOT_FOUND", "프로젝트가 없습니다.")
        if row["is_demo"]:
            raise StoreError("FORBIDDEN", "예시는 설정의 '둘러보기 예시'에서 지웁니다.")
        return row

    def patch_project(self, project_id: int, p: ProjectPatch) -> dict:
        v = redact(p.model_dump(exclude_unset=True))
        if v.get("title", "") is None:
            raise StoreError("INVALID", "프로젝트 이름을 입력하세요.")
        if "goal" in v:
            v["goal"] = v["goal"] or ""
        with self.tx() as cur:
            old = self._project(cur, project_id)
            if v.get("engine_key") and (old["kind"] != "internal" or not cur.execute(
                    "SELECT 1 FROM public.projects WHERE workspace_id = %s AND key = %s", [old["workspace_id"], v["engine_key"]]).fetchone()):
                raise StoreError("NOT_FOUND", "일반 프로젝트를 이 작업 공간의 ThinkLayer 프로젝트에만 연결할 수 있습니다.")
            v = {k: x for k, x in v.items() if x != old[k]}
            if "engine_key" in v:
                v |= {"share_plan": False, "share_evaluation": False}
            if v:
                self._update(cur, "projects", project_id, v)
                self.audit(cur, None, "project", project_id, "update", v.get("title", old["title"]), before={k: old[k] for k in v}, after=v)
            return {"ok": True}

    def _contents(self, cur, project_id: int) -> dict:
        return cur.execute(
            "WITH r AS (SELECT id FROM studio.runs WHERE project_id = %s) SELECT (SELECT count(*) FROM r) AS runs, "
            "(SELECT count(*) FROM studio.tasks WHERE run_id IN (SELECT id FROM r)) AS tasks, "
            "(SELECT count(*) FROM studio.time_entries WHERE run_id IN (SELECT id FROM r)) AS times, "
            "(SELECT count(*) FROM studio.costs WHERE run_id IN (SELECT id FROM r)) AS costs, "
            "(SELECT count(*) FROM studio.artifacts WHERE run_id IN (SELECT id FROM r)) AS artifacts", [project_id]).fetchone()

    def project_contents(self, project_id: int) -> dict:
        """지우기 전에 함께 사라질 기록을 보여준다."""
        with self.tx() as cur:
            self._project(cur, project_id)
            return self._contents(cur, project_id)

    def delete_project(self, project_id: int) -> dict:
        """실행, 시간, 비용까지 모두 지운다. 지웠다는 사실과 건수만 남긴다. ThinkLayer 엔진의 기록은 건드리지 않는다."""
        with self.tx() as cur:
            old = self._project(cur, project_id)
            if cur.execute("SELECT 1 FROM studio.time_entries t JOIN studio.runs r ON r.id = t.run_id "
                           "WHERE r.project_id = %s AND t.ended_at IS NULL", [project_id]).fetchone():
                raise StoreError("CONFLICT", "이 프로젝트의 타이머가 돌고 있습니다. 먼저 종료하세요.")
            gone = self._contents(cur, project_id)
            cur.execute("DELETE FROM studio.projects WHERE id = %s", [project_id])
            self.audit(cur, None, "project", project_id, "delete", old["title"], before=gone)
            return gone

    @staticmethod
    def _scenario(key: str | None, persona: str, seed: int, given: dict) -> dict:
        from . import sim
        if key not in sim.SCENARIOS:
            raise StoreError("NOT_FOUND", "시나리오를 고르세요.")
        pub = sim.SCENARIOS[key].PUBLIC
        if persona not in [x["key"] for x in pub["personas"]]:
            raise StoreError("INVALID", "이 시나리오가 지원하지 않는 고객 유형입니다.")
        fill = {k: pub[k] for k in ("contract_krw", "target_hours", "cap_hours", "duration_days", "source") if not given.get(k)}
        return {**fill, "scenario_key": key, "scenario_version": pub["version"], "persona": persona, "seed": seed,
                "blind": "practice"}

    def replicate(self, run_id: int, r: Replicate) -> dict:
        """같은 과제를 다른 조건으로 다시 실행한다. 앞선 실행을 봤다는 사실을 남긴다."""
        with self.tx() as cur:
            src = self.run(cur, run_id)
            if src["is_demo"]:
                raise StoreError("INVALID", "데모는 재실험의 기준으로 쓸 수 없습니다.")
            if src["kind"] == "simulation" and not self.settings(cur)["simulation_enabled"]:
                raise StoreError("FORBIDDEN", "모의 외주 실험이 꺼져 있습니다.")
            base = cur.execute("SELECT * FROM studio.baselines WHERE run_id = %s AND version = 1", [run_id]).fetchone()
            keep = ("project_id", "task_key", "budget_krw", "target_hours", "cap_hours", "duration_days", "customer_mode",
                    "scenario_key", "scenario_version", "seed", "persona", "source")
            values = {k: src[k] for k in keep} | {
                "contract_krw": base["contract_krw"] if base else src["contract_krw"], "label": redact(r.label), "env": r.env,
                "conditions": r.conditions, "prior_exposure": True,
                "status": "review" if src["kind"] == "simulation" else "plan",
                "blind": "practice" if src["scenario_key"] else "none",
                "baseline_run_id": run_id if r.compare_to_source else None}
            new = self._insert(cur, "runs", values)
            if src["customer_mode"] == "none":
                cur.execute("INSERT INTO studio.requirements (run_id, title, body, scope, acceptance, required) "
                            "SELECT %s, title, body, scope, acceptance, required FROM studio.requirements "
                            "WHERE run_id = %s ORDER BY id", [new["id"], run_id])
            self.audit(cur, new["id"], "run", new["id"], "replicate", r.label, reason=f"{src['label']}에서 복제")
            return {"project_id": new["project_id"], "run_id": new["id"]}

    def patch_run(self, run_id: int, p: RunPatch) -> dict:
        v = p.model_dump(exclude_unset=True)
        with self.tx() as cur:
            run = self.editable(cur, run_id, closed_ok=not (set(v) - {"retro", "baseline_run_id", "representative", "label"}))
            if "contract_krw" in v and run["status"] not in ("review", "proposal"):
                raise StoreError("CONFLICT", "합의한 금액은 변경 요청으로만 바꿉니다.")
            if "contract_krw" in v and run["kind"] == "internal":
                raise StoreError("INVALID", "일반 프로젝트에는 계약 금액이 없습니다.")
            if v.get("baseline_run_id") is not None:
                base = self.run(cur, v["baseline_run_id"], lock=False)
                if base["id"] == run_id or base["task_key"] != run["task_key"]:
                    raise StoreError("INVALID", "같은 과제의 다른 실행만 비교 기준이 됩니다.")
            if v.pop("representative", None):
                if run["status"] not in ("accepted", "retro") or run["is_demo"]:
                    raise StoreError("INVALID", "인수된 모의 외주만 대표로 정할 수 있습니다.")
                cur.execute("UPDATE studio.runs SET representative = false WHERE task_key = %s AND representative", [run["task_key"]])
                v["representative"] = True
            if "retro" in v and run["status"] not in CLOSED:
                raise StoreError("CONFLICT", "회고는 실행이 끝난 뒤 적습니다.")
            v = redact(v)
            if v:
                self._update(cur, "runs", run_id, v)
                self.audit(cur, run_id, "run", run_id, "update", before={k: run[k] for k in v}, after=v)
            return {"ok": True}

    def _baseline(self, cur, run: dict, reason: str) -> None:
        reqs = cur.execute("SELECT id, title, body, scope, acceptance, required, revision FROM studio.requirements "
                           "WHERE run_id = %s ORDER BY id", [run["id"]]).fetchall()
        cur.execute("INSERT INTO studio.baselines (run_id, version, reason, contract_krw, due_at, requirements) VALUES "
                    "(%s, (SELECT coalesce(max(version), 0) + 1 FROM studio.baselines WHERE run_id = %s), %s, %s, %s, %s)",
                    [run["id"], run["id"], reason, run["contract_krw"], run["due_at"], Jsonb(reqs)])

    def gates(self, cur, run: dict) -> list[str]:
        """인수(완료)를 막는 이유. 비어 있으면 진행할 수 있다."""
        out, rid = [], run["id"]
        reqs = cur.execute(
            "SELECT q.title, EXISTS (SELECT 1 FROM studio.tests t WHERE t.requirement_id = q.id AND t.required) AS tested "
            "FROM studio.requirements q WHERE q.run_id = %s AND q.scope = 'in' AND q.required ORDER BY q.id", [rid]).fetchall()
        tests = cur.execute(
            "SELECT t.title, l.result, l.created_at FROM studio.tests t LEFT JOIN LATERAL (SELECT result, created_at "
            "FROM studio.test_results WHERE test_id = t.id ORDER BY id DESC LIMIT 1) l ON true "
            "WHERE t.run_id = %s AND t.required ORDER BY t.id", [rid]).fetchall()
        out += [f"검증 항목이 없는 요구사항: {q['title']}" for q in reqs if not q["tested"]]
        out += [f"{'검증하지 않음' if t['result'] is None else '검증 실패'}: {t['title']}" for t in tests if t["result"] != "pass"]
        if not tests:
            out.append("통과한 필수 검증이 하나 이상 필요합니다.")
        if run["kind"] == "simulation":
            art = cur.execute("SELECT id, version FROM studio.artifacts WHERE run_id = %s ORDER BY version DESC LIMIT 1", [rid]).fetchone()
            if not art:
                out.append("제출한 산출물이 없습니다.")
            elif run["scenario_key"]:
                ev = cur.execute("SELECT passed FROM studio.evaluations WHERE artifact_id = %s ORDER BY id DESC LIMIT 1", [art["id"]]).fetchone()
                if not ev or not ev["passed"]:
                    out.append(f"최신 산출물(v{art['version']})이 채점을 통과하지 않았습니다.")
            if cur.execute("SELECT 1 FROM studio.changes WHERE run_id = %s AND status IN ('pending', 'held', 'quoted') LIMIT 1", [rid]).fetchone():
                out.append("처리하지 않은 변경 요청이 있습니다.")
        if cur.execute("SELECT 1 FROM studio.time_entries WHERE run_id = %s AND ended_at IS NULL", [rid]).fetchone():
            out.append("실행 중인 타이머를 먼저 종료하세요.")
        return out

    def _block(self, gates: list[str]) -> None:
        if gates:
            raise StoreError("INCOMPLETE", " / ".join(gates))

    def transition(self, run_id: int, to: str, reason: str = "") -> dict:
        with self.tx() as cur:
            run = self.editable(cur, run_id, closed_ok=to == "retro")
            now, frm = datetime.now(UTC), run["status"]
            if to not in NEXT.get(run["kind"], {}).get(frm, ()):
                raise StoreError("CONFLICT", f"지금 상태({frm})에서는 '{to}'로 바꿀 수 없습니다.")
            back = frm in ("verify", "deliver") and to == "develop"
            if (back or to in ("lost", "stopped")) and not reason.strip():
                raise StoreError("INVALID", "이유를 적어 주세요.")
            v: dict = {"status": to}
            if to == "agreed":
                if run["contract_krw"] is None:
                    raise StoreError("INCOMPLETE", "합의할 금액을 먼저 정하세요.")
                if not cur.execute("SELECT 1 FROM studio.requirements WHERE run_id = %s AND scope = 'in' LIMIT 1", [run_id]).fetchone():
                    raise StoreError("INCOMPLETE", "범위에 포함할 요구사항이 하나 이상 필요합니다.")
            if to == "develop" and run["started_at"] is None:
                v["started_at"] = now
                if run["duration_days"]:
                    v |= {"due_at": now + timedelta(days=run["duration_days"]), "start_vday": run["virtual_day"],
                          "due_vday": run["virtual_day"] + run["duration_days"]}
            if back:
                self._insert(cur, "reviews", {"run_id": run_id, "artifact_id": self._latest_artifact(cur, run_id), "result": "returned",
                                              "self_review": run["customer_mode"] == "none", "note": redact(reason)})
                self._insert(cur, "tasks", {"run_id": run_id, "title": f"재작업: {redact(reason)[:200]}"})
                v |= {"delivered_at": None, "delivered_vday": None}
            if to == "deliver":
                if self._latest_artifact(cur, run_id) is None:
                    raise StoreError("INCOMPLETE", "납품할 산출물을 먼저 등록하세요.")
                v |= {"delivered_at": now, "delivered_vday": run["virtual_day"]}
            if to == "done":
                self._block(self.gates(cur, run))
                self._insert(cur, "reviews", {"run_id": run_id, "artifact_id": self._latest_artifact(cur, run_id),
                                              "result": "accepted", "self_review": True})
            if to in ("done", "lost", "stopped"):
                v |= {"ended_at": now, "close_reason": redact(reason)}
                if cur.execute("SELECT 1 FROM studio.time_entries WHERE run_id = %s AND ended_at IS NULL", [run_id]).fetchone():
                    raise StoreError("CONFLICT", "실행 중인 타이머를 먼저 종료하세요.")
                cur.execute("UPDATE studio.holds SET ended_at = now() WHERE run_id = %s AND ended_at IS NULL", [run_id])
            new = {**run, **self._update(cur, "runs", run_id, v)}
            if to == "agreed":
                self._baseline(cur, new, "계약 합의")
            if to == "develop" and v.get("due_vday") is not None and run["scenario_key"]:
                from . import sim
                sim.schedule(cur, new)
            self.audit(cur, run_id, "run", run_id, "status", before={"status": frm}, after={"status": to}, reason=reason)
            return {"status": to}

    @staticmethod
    def _latest_artifact(cur, run_id: int) -> int | None:
        row = cur.execute("SELECT id FROM studio.artifacts WHERE run_id = %s ORDER BY version DESC LIMIT 1", [run_id]).fetchone()
        return row and row["id"]

    def accept(self, run_id: int) -> dict:
        """인수는 한 번만 기록한다. 채점 통과와 별개로 사람이 확인한다."""
        with self.tx() as cur:
            run = self.editable(cur, run_id)
            if run["status"] != "deliver":
                raise StoreError("CONFLICT", "납품한 뒤에 인수할 수 있습니다.")
            self._block(self.gates(cur, run))
            now = datetime.now(UTC)
            self._insert(cur, "reviews", {"run_id": run_id, "artifact_id": self._latest_artifact(cur, run_id), "result": "accepted",
                                          "self_review": run["customer_mode"] == "none", "amount_krw": run["contract_krw"]})
            rep = not run["is_demo"] and not cur.execute(
                "SELECT 1 FROM studio.runs WHERE task_key = %s AND representative", [run["task_key"]]).fetchone()
            self._update(cur, "runs", run_id, {"status": "accepted", "accepted_at": now, "ended_at": now, "representative": rep})
            cur.execute("UPDATE studio.holds SET ended_at = now() WHERE run_id = %s AND ended_at IS NULL", [run_id])
            self.audit(cur, run_id, "run", run_id, "accept", after={"amount_krw": run["contract_krw"]})
            return {"status": "accepted", "amount_krw": run["contract_krw"], "representative": rep}

    def hold(self, run_id: int, kind: str, on: bool) -> dict:
        if kind not in ("paused", "customer_wait"):
            raise StoreError("INVALID", "대기 종류가 올바르지 않습니다.")
        with self.tx() as cur:
            run = self.run(cur, run_id)
            if run["status"] in CLOSED:
                raise StoreError("CONFLICT", "끝난 실행입니다.")
            if run["kind"] == "simulation" and not self.settings(cur)["simulation_enabled"]:
                raise StoreError("FORBIDDEN", "모의 외주 실험이 꺼져 있습니다.")
            self._hold(cur, run_id, kind, on)
            return {"ok": True}

    def _hold(self, cur, run_id: int, kind: str, on: bool) -> None:
        if on:
            cur.execute("INSERT INTO studio.holds (run_id, kind) VALUES (%s, %s) ON CONFLICT DO NOTHING", [run_id, kind])
            if kind == "paused":
                cur.execute("UPDATE studio.time_entries SET ended_at = now() WHERE run_id = %s AND ended_at IS NULL", [run_id])
        else:
            cur.execute("UPDATE studio.holds SET ended_at = now() WHERE run_id = %s AND kind = %s AND ended_at IS NULL", [run_id, kind])
        if kind == "paused":
            cur.execute("UPDATE studio.runs SET paused = %s WHERE id = %s", [on, run_id])
        self.audit(cur, run_id, "run", run_id, f"{kind}_{'on' if on else 'off'}")

    # --- 실행 안의 기록 ---

    def create(self, run_id: int, kind: str, body: In) -> dict:
        with self.tx() as cur:
            run = self.editable(cur, run_id, closed_ok=kind in AFTER_CLOSE)
            v = redact(body.model_dump())
            self._own(cur, run_id, v)
            if kind == "changes" and run["status"] not in ("develop", "verify", "deliver"):
                raise StoreError("CONFLICT", "변경 요청은 착수한 뒤에 만듭니다. 그 전에는 요구사항을 고치세요.")
            row = self._insert(cur, KINDS[kind][1], {"run_id": run_id, **v})
            self.audit(cur, run_id, kind, row["id"], "create", v.get("title") or v.get("agent") or v.get("note") or "", after=v)
            return row

    def common_cost(self, body: Cost) -> dict:
        """어느 프로젝트에도 속하지 않는 비용(공통 구독, 서버 등)"""
        with self.tx() as cur:
            row = self._insert(cur, "costs", {"run_id": None, "workspace_id": self.ws(cur), **redact(body.model_dump())})
            self.audit(cur, None, "costs", row["id"], "create", body.note)
            return row

    # --- 월 고정비 ---

    def post_fixed(self, cur) -> None:
        """결제일이 지난 달마다 비용을 한 번 기록한다. 31일이 없는 달은 말일에 낸 것으로 본다."""
        today = datetime.now(ZoneInfo(DEFAULTS["timezone"])).date()
        cur.execute(
            "INSERT INTO studio.costs (workspace_id, category, basis, amount_krw, incurred_on, note, vendor, receipt, vat_krw, fixed_id, month) "
            "SELECT f.workspace_id, f.category, CASE WHEN f.varies THEN 'estimate' ELSE 'actual' END, f.amount_krw, d.due, f.name, f.vendor, f.receipt, f.vat_krw, f.id, g.m::date "
            "FROM studio.fixed_costs f CROSS JOIN LATERAL generate_series(f.start_month::timestamp, least(%s::date, f.end_month)::timestamp, '1 month') g(m) "
            "CROSS JOIN LATERAL (SELECT least(g.m::date + f.pay_day - 1, (g.m + interval '1 month - 1 day')::date) AS due) d "
            "WHERE f.workspace_id = %s AND d.due <= %s ON CONFLICT (fixed_id, month) DO NOTHING", [today, self.ws(cur), today])

    def save_fixed(self, body: FixedCost, fixed_id: int | None = None) -> dict:
        """금액이나 결제일을 바꾸면 이번 달부터 적용한다. 지난달 기록과 직접 고친 기록은 그대로 둔다."""
        v = redact(body.model_dump())
        for k in ("start_month", "end_month"):
            v[k] = v[k] and v[k].replace(day=1)
        with self.tx() as cur:
            if fixed_id is None:
                row = self._insert(cur, "fixed_costs", {"workspace_id": self.ws(cur), **v})
                self.audit(cur, None, "fixed_costs", row["id"], "create", body.name, after=v)
            else:
                self.post_fixed(cur)
                old = self._fixed(cur, fixed_id)
                if v["start_month"] != old["start_month"]:
                    raise StoreError("INVALID", "시작한 달은 바꿀 수 없습니다. 잘못 등록했다면 삭제하고 다시 등록하세요.")
                row = self._update(cur, "fixed_costs", fixed_id, v)
                month = datetime.now(ZoneInfo(DEFAULTS["timezone"])).date().replace(day=1)
                # 이번 달과 마지막 달 뒤의 자동 기록을 지우면 아래 post_fixed가 바뀐 내용으로 다시 남긴다. 사람이 고친 기록은 지우지 않는다
                cur.execute("DELETE FROM studio.costs c WHERE fixed_id = %s AND (month = %s OR month > %s) AND NOT EXISTS (SELECT 1 FROM studio.audit_log a "
                            "WHERE a.entity = 'costs' AND a.entity_id = c.id AND a.action = 'update')", [fixed_id, month, v["end_month"]])
                diff = [k for k in v if v[k] != old[k]]
                self.audit(cur, None, "fixed_costs", fixed_id, "update", body.name, {k: old[k] for k in diff}, {k: v[k] for k in diff})
            self.post_fixed(cur)
            return row

    def delete_fixed(self, fixed_id: int) -> dict:
        """잘못 등록한 고정비를 지운다. 자동으로 남긴 기록도 함께 지운다."""
        with self.tx() as cur:
            old = self._fixed(cur, fixed_id)
            n = cur.execute("SELECT count(*) AS n FROM studio.costs WHERE fixed_id = %s", [fixed_id]).fetchone()["n"]
            cur.execute("DELETE FROM studio.fixed_costs WHERE id = %s", [fixed_id])
            self.audit(cur, None, "fixed_costs", fixed_id, "delete", old["name"], before={**old, "costs": n})
            return {"costs": n}

    def _fixed(self, cur, fixed_id: int) -> dict:
        row = cur.execute("SELECT * FROM studio.fixed_costs WHERE id = %s AND workspace_id = %s FOR UPDATE", [fixed_id, self.ws(cur)]).fetchone()
        if not row:
            raise StoreError("NOT_FOUND", "월 고정비가 없습니다.")
        return row

    def update(self, kind: str, row_id: int, changes: dict) -> dict:
        model, table, can = KINDS[kind]
        if not can:
            raise StoreError("FORBIDDEN", "이 기록은 고치지 않고 새로 추가합니다.")
        with self.tx() as cur:
            old = cur.execute(f"SELECT * FROM studio.{table} WHERE id = %s", [row_id]).fetchone()
            if not old or (old["run_id"] is None and old["workspace_id"] != self.ws(cur)):
                raise StoreError("NOT_FOUND", "기록이 없습니다.")
            if old["run_id"] is not None:  # 공통 비용은 프로젝트에 속하지 않는다
                self.editable(cur, old["run_id"], closed_ok=kind in AFTER_CLOSE)
            if kind == "tasks":
                old = cur.execute("SELECT * FROM studio.tasks WHERE id=%s FOR UPDATE", [row_id]).fetchone()
                trace = cur.execute("SELECT action FROM studio.audit_log WHERE entity='orca_attempt' AND entity_id=%s "
                                    "AND run_id=%s ORDER BY id DESC LIMIT 1", [row_id, old["run_id"]]).fetchone()
                if trace and trace["action"] == "attach":
                    raise StoreError("CONFLICT", "연결된 실행을 먼저 정산하세요.")
            merged = model.model_validate({**{k: old[k] for k in model.model_fields}, **changes})
            v = redact(merged.model_dump())
            if old["run_id"] is not None:
                self._own(cur, old["run_id"], v)
            if kind == "requirements":
                v["revision"] = old["revision"] + 1
            row = self._update(cur, table, row_id, v)
            diff = [k for k in v if v[k] != old[k]]
            self.audit(cur, old["run_id"], kind, row_id, "update", v.get("title") or "", {k: old[k] for k in diff}, {k: v[k] for k in diff})
            return row

    def add_result(self, test_id: int, body: TestResult) -> dict:
        if body.result == "pass" and not body.evidence:
            raise StoreError("INVALID", "통과로 기록하려면 증거가 필요합니다.")
        with self.tx() as cur:
            test = cur.execute("SELECT * FROM studio.tests WHERE id = %s", [test_id]).fetchone()
            if not test:
                raise StoreError("NOT_FOUND", "검증 항목이 없습니다.")
            self.editable(cur, test["run_id"])
            row = self._insert(cur, "test_results", {"test_id": test_id, **redact(body.model_dump())})
            self.audit(cur, test["run_id"], "tests", test_id, body.result, test["title"], reason=body.actual)
            return row

    def add_artifact(self, run_id: int, body: Artifact) -> dict:
        with self.tx() as cur:
            self.editable(cur, run_id)
            version = cur.execute("SELECT coalesce(max(version), 0) + 1 AS v FROM studio.artifacts WHERE run_id = %s", [run_id]).fetchone()["v"]
            row = self._insert(cur, "artifacts", {"run_id": run_id, "version": version, **body.model_dump(),
                                                  "sha256": hashlib.sha256(body.content.encode()).hexdigest()})
            self.audit(cur, run_id, "artifacts", row["id"], "create", f"{body.name} v{version}")
            return {"id": row["id"], "version": version}

    def artifact(self, artifact_id: int) -> dict:
        with self.tx() as cur:
            row = cur.execute("SELECT * FROM studio.artifacts WHERE id = %s", [artifact_id]).fetchone()
            if not row:
                raise StoreError("NOT_FOUND", "산출물이 없습니다.")
            return row

    # --- 변경 요청 ---

    def screen(self, screen_id: int) -> dict:
        with self.tx() as cur:
            row = cur.execute("SELECT c.mime, c.image FROM studio.screens c JOIN public.workspaces w ON w.id = c.workspace_id "
                              "WHERE c.id = %s AND w.key = %s", [screen_id, self.workspace]).fetchone()
            if not row:
                raise StoreError("NOT_FOUND", "화면이 없습니다.")
            return row

    def decide_change(self, change_id: int, decision: str, revision: int, reason: str = "", delta_krw: int | None = None,
                      delta_hours: float | None = None, delta_days: int | None = None) -> dict:
        with self.tx() as cur:
            row = cur.execute("SELECT run_id FROM studio.changes WHERE id = %s", [change_id]).fetchone()
            if not row:
                raise StoreError("NOT_FOUND", "변경 요청이 없습니다.")
            run = self.editable(cur, row["run_id"])
            c = cur.execute("SELECT * FROM studio.changes WHERE id = %s FOR UPDATE", [change_id]).fetchone()
            if c["status"] in ("agreed", "rejected"):
                raise StoreError("CONFLICT", "이미 처리한 요청입니다.")
            if c["revision"] != revision:
                raise StoreError("CONFLICT", "그사이 요청 내용이 바뀌었습니다. 새 내용을 확인한 뒤 결정하세요.")
            expired = c["status"] == "expired" or (c["expires_at"] and c["expires_at"] < datetime.now(UTC))
            if expired and decision not in ("reopen", "reject"):
                raise StoreError("CONFLICT", "기한이 지난 요청입니다. 다시 열거나 거절하세요.")
            v: dict = {"revision": revision + 1, "decided_at": datetime.now(UTC), "reason": redact(reason)}
            edits = {"delta_krw": delta_krw, "delta_hours": delta_hours, "delta_days": delta_days}
            v |= {k: x for k, x in edits.items() if x is not None and decision in ("quote", "agree")}
            match decision:
                case "hold" | "reject":
                    if not reason.strip():
                        raise StoreError("INVALID", "판단한 이유를 적어 주세요.")
                    v["status"] = "held" if decision == "hold" else "rejected"
                case "reopen":
                    v |= {"status": "pending", "expires_at": None,
                          "expires_vday": None if c["expires_vday"] is None else run["virtual_day"] + 5}
                case "quote" | "agree":
                    v["status"] = "quoted"
                case _:
                    raise StoreError("INVALID", "결정 종류가 올바르지 않습니다.")
            new = self._update(cur, "changes", change_id, v)
            self.audit(cur, run["id"], "changes", change_id, decision, c["title"], {"status": c["status"]}, {"status": v["status"]}, reason)
            answer = "yes"
            if decision == "agree":
                if run["scenario_key"]:
                    from . import sim
                    answer = sim.change_answer(cur, run, new)
                if answer == "yes":
                    self._agree(cur, run["id"], new)
            final = cur.execute("SELECT status, revision FROM studio.changes WHERE id = %s", [change_id]).fetchone()
            return {**final, "customer": answer if decision == "agree" and run["scenario_key"] else None}

    def _agree(self, cur, run_id: int, c: dict) -> None:
        run = self.run(cur, run_id)
        v = {k: max(0, run[k] + c[d]) for k, d in (("contract_krw", "delta_krw"), ("target_hours", "delta_hours"), ("cap_hours", "delta_hours"))
             if run[k] is not None}
        if run["kind"] == "simulation" and run["contract_krw"] is None:
            v["contract_krw"] = max(0, c["delta_krw"])
        if run["due_at"] and c["delta_days"]:
            v |= {"due_at": run["due_at"] + timedelta(days=c["delta_days"]), "due_vday": None if run["due_vday"] is None else run["due_vday"] + c["delta_days"]}
        self._update(cur, "changes", c["id"], {"status": "agreed", "decided_at": datetime.now(UTC)})
        self._insert(cur, "requirements", {"run_id": run_id, "title": c["title"], "body": c["body"],
                                           "source_message_id": c["source_message_id"]})
        new = {**run, **(self._update(cur, "runs", run_id, v) if v else {})}
        self._baseline(cur, new, f"변경 합의: {c['title']}")
        self.audit(cur, run_id, "changes", c["id"], "agreed", c["title"], {k: run[k] for k in v}, v)

    # --- 대화와 가상 고객 ---

    def message(self, run_id: int, body: str, client_key: str, author: str = "me") -> dict:
        """일반 실행에서는 대화 기록만 남긴다. 시나리오 고객이 있으면 답변을 만든다."""
        if not body.strip() or len(body) > 4000 or author not in ("me", "customer") or not 8 <= len(client_key) <= 80:
            raise StoreError("INVALID", "메시지는 1~4000자로 적어 주세요.")
        with self.tx() as cur:
            run = self.editable(cur, run_id)
            if run["scenario_key"] and author != "me":
                raise StoreError("INVALID", "가상 고객의 말은 직접 적을 수 없습니다.")
            row = cur.execute("INSERT INTO studio.messages (run_id, author, body, virtual_day, client_key) VALUES (%s,%s,%s,%s,%s) "
                              "ON CONFLICT (run_id, client_key) DO NOTHING RETURNING id",
                              [run_id, author, redact(body), run["virtual_day"] if run["scenario_key"] else None, client_key]).fetchone()
            if row and run["scenario_key"]:
                from . import sim
                sim.reply(cur, run, row["id"], body)
            return {"duplicate": row is None}

    def advance(self, run_id: int, from_day: int, from_event: int) -> dict:
        """시나리오 시계를 다음 사건으로 옮긴다. 같은 요청이 다시 와도 한 번만 움직인다."""
        with self.tx() as cur:
            run = self.editable(cur, run_id)
            if not run["scenario_key"]:
                raise StoreError("FORBIDDEN", "가상 고객이 없는 실행입니다.")
            from . import sim
            if run["virtual_day"] != from_day or self.event_no(cur, run_id) != from_event:
                return {"virtual_day": run["virtual_day"], "moved": False}
            event = sim.next_event(cur, run)
            day = max(run["virtual_day"], event["day"])
            for c in cur.execute("UPDATE studio.changes SET status = 'expired', revision = revision + 1 WHERE run_id = %s "
                                 "AND status IN ('pending', 'held', 'quoted') AND expires_vday < %s RETURNING id, title", [run_id, day]).fetchall():
                self.audit(cur, run_id, "changes", c["id"], "expired", c["title"])
            sim.fire(cur, run, event, lambda c: self._agree(cur, run_id, c))
            self._update(cur, "runs", run_id, {"virtual_day": day})
            return {"virtual_day": day, "moved": True}

    @staticmethod
    def event_no(cur, run_id: int) -> int:
        return cur.execute("SELECT count(*) AS n FROM studio.sim_events WHERE run_id = %s AND fired_at IS NOT NULL", [run_id]).fetchone()["n"]

    def evaluate(self, run_id: int) -> dict:
        with self.tx() as cur:
            run = self.editable(cur, run_id)
            if not run["scenario_key"]:
                raise StoreError("FORBIDDEN", "자동 채점은 시나리오가 있는 모의 외주에서만 씁니다.")
            art = cur.execute("SELECT * FROM studio.artifacts WHERE run_id = %s ORDER BY version DESC LIMIT 1", [run_id]).fetchone()
            if not art or art["kind"] != "csv":
                raise StoreError("INCOMPLETE", "최신 산출물로 CSV를 등록한 뒤 채점하세요.")
            from . import sim
            result = {**sim.scenario(run).grade(art["content"], run["seed"]), "discovery": sim.discovery(cur, run)}
            row = self._insert(cur, "evaluations", {"run_id": run_id, "artifact_id": art["id"], "passed": result["passed"], "summary": result})
            self.audit(cur, run_id, "evaluations", row["id"], "pass" if result["passed"] else "fail", f"{art['name']} v{art['version']}")
            return result

    def solution(self, run_id: int, confirm: bool) -> dict:
        """끝나기 전에 정답을 보면 비블라인드로 바뀌고 공식 비교에서 빠진다."""
        with self.tx() as cur:
            run = self.run(cur, run_id)
            if not run["scenario_key"]:
                raise StoreError("NOT_FOUND", "해설이 없는 실행입니다.")
            if run["status"] not in CLOSED and run["blind"] != "unblinded":
                if not confirm:
                    raise StoreError("CONFLICT", "아직 끝나지 않은 실행입니다. 해설을 열면 공식 비교에서 제외됩니다.")
                self._update(cur, "runs", run_id, {"blind": "unblinded"})
                self.audit(cur, run_id, "run", run_id, "unblind")
            from . import sim
            return {"facts": sim.scenario(run).SOLUTION}

    def data_file(self, run_id: int, name: str) -> str:
        with self.tx() as cur:
            run = self.run(cur, run_id, lock=False)
            if not run["scenario_key"]:
                raise StoreError("NOT_FOUND", "자료가 없습니다.")
            from . import sim
            s = sim.scenario(run)
            if name not in [f["name"] for f in s.PUBLIC["files"]]:
                raise StoreError("NOT_FOUND", "자료가 없습니다.")
            return s.data_file(name, run["seed"])

    # --- 시간 ---

    def timer(self, cur) -> dict | None:
        return cur.execute("SELECT t.id, t.run_id, t.category, t.started_at, t.note, p.title AS project_title, p.id AS project_id "
                           "FROM studio.time_entries t LEFT JOIN studio.runs r ON r.id = t.run_id LEFT JOIN studio.projects p "
                           "ON p.id = r.project_id WHERE t.ended_at IS NULL AND NOT t.is_demo").fetchone()

    def start_timer(self, run_id: int | None, category: str, note: str = "") -> dict:
        with self.tx() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(7410002)")
            if self.timer(cur):
                raise StoreError("CONFLICT", "이미 실행 중인 타이머가 있습니다. 먼저 종료하세요.")
            if run_id is not None:
                self.editable(cur, run_id, closed_ok=category == "support")
            self._insert(cur, "time_entries", {"run_id": run_id, "category": category, "note": redact(note)})
            return self.timer(cur)

    def stop_timer(self) -> dict:
        with self.tx() as cur:
            row = cur.execute("UPDATE studio.time_entries SET ended_at = now() WHERE ended_at IS NULL AND NOT is_demo RETURNING *").fetchone()
            if not row:
                raise StoreError("NOT_FOUND", "실행 중인 타이머가 없습니다.")
            self.audit(cur, row["run_id"], "time", row["id"], "stop", row["category"])
            return row

    def save_time(self, e: TimeEntry, entry_id: int | None = None) -> dict:
        """직접 추가하거나 고친다. 이유와 이전 값을 남긴다."""
        if e.ended_at > datetime.now(UTC) + timedelta(minutes=1) or e.ended_at <= e.started_at:
            raise StoreError("INVALID", "종료는 시작보다 뒤, 현재보다 앞이어야 합니다.")
        with self.tx() as cur:
            if e.run_id is not None:
                self.editable(cur, e.run_id, closed_ok=True)
            v = {**redact(e.model_dump(exclude={"reason"})), "manual": True}
            old = None
            if entry_id is not None:
                old = cur.execute("SELECT * FROM studio.time_entries WHERE id = %s AND ended_at IS NOT NULL AND NOT is_demo FOR UPDATE",
                                  [entry_id]).fetchone()
                if not old:
                    raise StoreError("NOT_FOUND", "고칠 수 있는 시간 기록이 없습니다.")
            row = self._update(cur, "time_entries", entry_id, v) if old else self._insert(cur, "time_entries", v)
            self.audit(cur, e.run_id, "time", row["id"], "update" if old else "manual", e.category,
                       old and {k: old[k] for k in v}, v, e.reason)
            return row

    # --- 설정 ---

    def patch_settings(self, p: SettingsPatch) -> dict:
        v = p.model_dump(exclude_unset=True)
        with self.tx() as cur:
            old = self.settings(cur)
            if v.get("simulation_enabled") is False and old["simulation_enabled"]:
                for r in cur.execute("SELECT r.id FROM studio.runs r JOIN studio.projects p ON p.id = r.project_id "
                                     "WHERE p.kind = 'simulation' AND NOT r.paused AND r.status <> ALL(%s)", [list(CLOSED)]).fetchall():
                    self._hold(cur, r["id"], "paused", True)
                cur.execute("UPDATE studio.time_entries t SET ended_at = now() FROM studio.runs r, studio.projects p WHERE t.run_id = r.id "
                            "AND p.id = r.project_id AND p.kind = 'simulation' AND t.ended_at IS NULL")
            cur.execute("UPDATE studio.settings SET data = data || %s", [Jsonb(v)])
            self.audit(cur, None, "settings", None, "update", before={k: old[k] for k in v}, after=v)
            return self.settings(cur)

    def set_availability(self, blocks: list[Block]) -> list[dict]:
        with self.tx() as cur:
            cur.execute("DELETE FROM studio.availability")
            for b in blocks:
                self._insert(cur, "availability", b.model_dump())
            self.audit(cur, None, "settings", None, "availability", after={"count": len(blocks)})
            return cur.execute("SELECT * FROM studio.availability ORDER BY dow, on_date, start_min").fetchall()

    # --- 받은 요청 ---

    def inbox(self, demo: bool = False) -> list[dict]:
        with self.tx() as cur:
            sim_on = self.settings(cur)["simulation_enabled"]
            changes = cur.execute(
                "SELECT c.*, CASE WHEN c.expires_at < now() THEN 'expired' ELSE c.status END AS status, r.contract_krw, r.target_hours, "
                "r.due_at, r.due_vday, r.virtual_day, r.scenario_key, r.is_demo, r.paused, p.id AS project_id, p.title AS project_title, p.kind "
                "FROM studio.changes c JOIN studio.runs r ON r.id = c.run_id JOIN studio.projects p ON p.id = r.project_id "
                "WHERE c.status IN ('pending', 'held', 'quoted', 'expired') AND r.status <> ALL(%s) "
                "AND r.is_demo = %s ORDER BY (c.status = 'held'), c.created_at", [list(CLOSED), demo]).fetchall()
            waiting = cur.execute(
                "SELECT r.*, p.title AS project_title, p.kind FROM studio.runs r JOIN studio.projects p ON p.id = r.project_id "
                "WHERE r.status = 'deliver' AND r.is_demo = %s ORDER BY r.delivered_at", [demo]).fetchall()
            for r in waiting:
                r["gates"] = self.gates(cur, r)
            items = cur.execute(
                "SELECT w.key AS workspace, pr.key AS project, pr.name AS project_title, i.key, i.kind, i.confirmed_revision, r.revision, "
                "r.action, r.title, r.content, r.rationale, r.alternatives, r.source, r.actor, r.created_at, cur.content AS current_content "
                "FROM public.items i JOIN public.item_revisions r ON r.item_id = i.id JOIN public.projects pr ON pr.id = i.project_id "
                "JOIN public.workspaces w ON w.id = i.workspace_id LEFT JOIN public.item_revisions cur ON cur.item_id = i.id "
                "AND cur.revision = i.confirmed_revision LEFT JOIN public.approvals a ON a.item_id = i.id AND a.revision = r.revision "
                "WHERE a.item_id IS NULL AND r.revision > coalesce(i.confirmed_revision, 0) ORDER BY r.created_at").fetchall() if not demo else []
        off = [x for x in (*changes, *waiting) if x["kind"] == "simulation" and not sim_on and not demo]
        return [*({"type": "change", **c} for c in changes if c not in off), *({"type": "acceptance", **r} for r in waiting if r not in off),
                *({"type": "proposal", **i} for i in items)]

    def decide_proposal(self, workspace: str, project: str, key: str, revision: int, approve: bool, reason: str = "") -> dict:
        if not approve and not reason.strip():
            raise StoreError("INVALID", "돌려보내는 이유를 적어 주세요.")
        return Store(self.url, workspace, self.actor, "human").decide_item(project, key, revision, approve, reason)


def jsonable(v: Any) -> Any:
    from decimal import Decimal
    if isinstance(v, dict):
        return {k: jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [jsonable(x) for x in v]
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    if isinstance(v, Decimal):
        return int(v) if v == v.to_integral_value() else float(v)
    return v
