"""기록 서비스. CLI와 MCP가 같은 규칙을 쓴다."""

import re
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .redact import redact
from evaluation_mcp.service import coverage
from project_mcp.service import progress, SEOUL
from datetime import datetime

# 한 에이전트가 같은 실패를 이만큼 겪으면 방법을 바꾸고, 그래도 안 되면 넘긴다
CHANGE_METHOD, HAND_OFF = 2, 3
# 실행 r을 다른 에이전트나 사람이 확인한 마지막 결과. 확인한 기록은 확인한 쪽의 실행에 남고 data로 r을 가리킨다
REVIEW = ("LEFT JOIN LATERAL (SELECT e.outcome AS review, e.actor AS reviewed_by, e.title AS review_title FROM public.events e "
          "WHERE e.project_id = r.project_id AND e.kind = 'verification' AND e.data->'reviews_run_id' = to_jsonb(r.id) "
          "AND (e.actor_kind, e.actor) <> (r.actor_kind, r.actor) ORDER BY e.id DESC LIMIT 1) v ON true ")
# 실행 r이 무언가를 만들거나 고쳤는가. 확인만 한 실행과 구분한다
WORKED = "EXISTS (SELECT 1 FROM events e WHERE e.run_id = r.id AND e.kind IN ('change', 'ui_change', 'fix'))"
FINAL_STATUSES = ("succeeded", "unverified", "failed", "blocked", "handed_off", "cancelled")


class StoreError(Exception):
    """code로 원인을 구분할 수 있는 사용자용 오류."""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code


@dataclass(frozen=True)
class Store:
    url: str
    workspace: str
    actor: str
    actor_kind: str = "agent"

    @contextmanager
    def _tx(self) -> Iterator[psycopg.Cursor]:
        try:
            with psycopg.connect(self.url, row_factory=dict_row) as conn, conn.cursor() as cur:
                cur.execute("SELECT set_config('thinklayer.workspace', %s, true)", [self.workspace])
                yield cur
        except psycopg.errors.InsufficientPrivilege as e:
            raise StoreError("FORBIDDEN", "이 계정에 허용되지 않은 작업입니다.") from e
        except (psycopg.errors.CheckViolation, psycopg.errors.DataError) as e:
            raise StoreError("INVALID", e.diag.message_primary or "입력값이 규칙에 맞지 않습니다.") from e
        except psycopg.errors.UniqueViolation as e:
            raise StoreError("CONFLICT", "같은 식별자의 기록이 이미 있습니다.") from e

    def _workspace(self, cur) -> dict:
        row = cur.execute("SELECT * FROM workspaces WHERE key = %s", [self.workspace]).fetchone()
        if not row:
            raise StoreError("NOT_FOUND", f"작업 공간 '{self.workspace}'이 없습니다.")
        return row

    def _project(self, cur, key: str) -> dict:
        ws = self._workspace(cur)
        row = cur.execute("SELECT * FROM projects WHERE workspace_id = %s AND key = %s", [ws["id"], key]).fetchone()
        if not row:
            raise StoreError("NOT_FOUND", f"작업 공간 '{self.workspace}'에 프로젝트 '{key}'가 없습니다.")
        return row

    def submit_studio_draft(self, submission) -> dict:
        from psycopg.types.json import Jsonb
        from .redact import redact

        data = submission.model_dump()
        if redact(data) != data or any(chr(0) in v for v in (submission.source, submission.origin, submission.draft)):
            raise StoreError("INVALID", "민감한 값이나 잘못된 문자를 제거하세요.")
        analysis = data["analysis"]
        if any(q not in submission.source for q in analysis["evidence"]):
            raise StoreError("INVALID", "직접 인용이 원문과 일치하지 않습니다.")
        with self._tx() as cur:
            code = cur.execute(
                "SELECT public.submit_studio_draft(%s,%s,%s,%s,%s,%s,%s,%s) AS code",
                [submission.project_id, submission.run_id, submission.phase, submission.expected_version,
                 submission.source, submission.origin, Jsonb(analysis), submission.draft]).fetchone()["code"]
            if code != "OK":
                raise StoreError(code, "대상, 등록 허용, 원문과 버전을 확인하세요. 기존 초안은 교체할 수 없습니다.")
        return {"run_id": submission.run_id, "phase": submission.phase, "version": submission.expected_version + 1}

    def _require_human(self) -> None:
        if self.actor_kind != "human":
            raise StoreError("FORBIDDEN", "사람만 할 수 있는 작업입니다.")

    # --- 작업 공간과 프로젝트 ---

    def add_workspace(self, name: str, kind: str) -> dict:
        self._require_human()
        with self._tx() as cur:
            return cur.execute(
                "INSERT INTO workspaces (key, name, kind) VALUES (%s, %s, %s) RETURNING *",
                [self.workspace, name, kind],
            ).fetchone()

    def list_workspaces(self) -> list[dict]:
        with self._tx() as cur:
            return cur.execute("SELECT * FROM workspaces ORDER BY key").fetchall()

    def add_project(self, key: str, name: str, kind: str, repo_url: str | None = None) -> dict:
        self._require_human()
        with self._tx() as cur:
            ws = self._workspace(cur)
            if (ws["kind"] == "client") != (kind == "client"):
                raise StoreError("INVALID", "client 프로젝트는 client 작업 공간에만, 나머지는 internal에만 만듭니다.")
            return cur.execute(
                "INSERT INTO projects (workspace_id, key, name, kind, repo_url) VALUES (%s, %s, %s, %s, %s) RETURNING *",
                [ws["id"], key, name, kind, repo_url],
            ).fetchone()

    def list_projects(self) -> list[dict]:
        with self._tx() as cur:
            ws = self._workspace(cur)
            return cur.execute(
                "SELECT key, name, kind, repo_url FROM projects WHERE workspace_id = %s ORDER BY key", [ws["id"]]
            ).fetchall()

    # --- 요구사항·제약·결정·선호 ---

    def propose_item(
        self, project: str, kind: str, key: str, title: str, content: str, rationale: str = "",
        alternatives: list[str] | None = None, source: str = "", retire: bool = False,
        expected_revision: int | None = None,
    ) -> dict:
        """새 버전을 제안한다. 확정값은 사람이 승인할 때까지 바뀌지 않는다."""
        if kind == "decision" and not rationale.strip():
            raise StoreError("INVALID", "결정에는 이유(rationale)가 필요합니다.")
        title, content, rationale, source = (redact(v) for v in (title, content, rationale, source))
        with self._tx() as cur:
            p = self._project(cur, project)
            cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", [f"item:{p['id']}:{key}"])
            item = cur.execute("SELECT * FROM items WHERE project_id = %s AND key = %s", [p["id"], key]).fetchone()
            if item and item["kind"] != kind:
                raise StoreError("CONFLICT", f"'{key}'는 이미 {item['kind']}로 등록되어 있습니다.")
            if not item:
                if retire:
                    raise StoreError("NOT_FOUND", f"폐기할 항목 '{key}'가 없습니다.")
                item = cur.execute(
                    "INSERT INTO items (workspace_id, project_id, kind, key) VALUES (%s, %s, %s, %s) RETURNING *",
                    [p["workspace_id"], p["id"], kind, key],
                ).fetchone()
            last = cur.execute(
                "SELECT coalesce(max(revision), 0) AS n FROM item_revisions WHERE item_id = %s", [item["id"]]
            ).fetchone()["n"]
            if expected_revision is not None and expected_revision != last:
                raise StoreError("CONFLICT", f"최신 버전은 {last}입니다. 다시 읽고 제안하세요.")
            rev = cur.execute(
                "INSERT INTO item_revisions (workspace_id, item_id, revision, action, title, content, rationale, "
                "alternatives, source, actor_kind, actor) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *",
                [p["workspace_id"], item["id"], last + 1, "retire" if retire else "set", title, content, rationale,
                 Jsonb(redact(alternatives or [])), source, self.actor_kind, self.actor],
            ).fetchone()
            return {"key": key, "kind": kind, "revision": rev["revision"], "state": "proposed",
                    "confirmed_revision": item["confirmed_revision"]}

    def decide_item(self, project: str, key: str, revision: int, approve: bool, reason: str = "") -> dict:
        """사람이 특정 버전을 승인하거나 거절한다."""
        self._require_human()
        with self._tx() as cur:
            p = self._project(cur, project)
            item = cur.execute(
                "SELECT * FROM items WHERE project_id = %s AND key = %s FOR UPDATE", [p["id"], key]
            ).fetchone()
            if not item or not cur.execute(
                "SELECT 1 FROM item_revisions WHERE item_id = %s AND revision = %s", [item["id"], revision]
            ).fetchone():
                raise StoreError("NOT_FOUND", f"'{key}'의 버전 {revision}이 없습니다.")
            if cur.execute(
                "SELECT 1 FROM approvals WHERE item_id = %s AND revision = %s", [item["id"], revision]
            ).fetchone():
                raise StoreError("CONFLICT", "이미 결정된 버전입니다. 바꾸려면 새 버전을 제안하세요.")
            if approve and item["confirmed_revision"] and revision < item["confirmed_revision"]:
                raise StoreError("CONFLICT", f"더 최신인 버전 {item['confirmed_revision']}이 이미 확정되었습니다.")
            cur.execute(
                "INSERT INTO approvals (workspace_id, item_id, revision, decision, decided_by, reason) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                [p["workspace_id"], item["id"], revision, "approved" if approve else "rejected", self.actor,
                 redact(reason)],
            )
            if approve:
                cur.execute("UPDATE items SET confirmed_revision = %s WHERE id = %s", [revision, item["id"]])
            return {"key": key, "revision": revision, "decision": "approved" if approve else "rejected"}

    def item_history(self, project: str, key: str) -> list[dict]:
        with self._tx() as cur:
            p = self._project(cur, project)
            rows = cur.execute(
                "SELECT r.revision, r.action, r.title, r.content, r.rationale, r.alternatives, r.source, r.actor_kind, "
                "r.actor, r.created_at, coalesce(a.decision, 'proposed') AS state, a.decided_by, a.reason, "
                "i.confirmed_revision = r.revision AS current "
                "FROM items i JOIN item_revisions r ON r.item_id = i.id "
                "LEFT JOIN approvals a ON a.item_id = r.item_id AND a.revision = r.revision "
                "WHERE i.project_id = %s AND i.key = %s ORDER BY r.revision",
                [p["id"], key],
            ).fetchall()
            if not rows:
                raise StoreError("NOT_FOUND", f"항목 '{key}'가 없습니다.")
            return rows

    # --- 작업 시도와 이력 ---

    def start_run(
        self, project: str, goal: str, task_ref: str | None = None, dispatch_ref: str | None = None,
        base_commit: str | None = None, continues_run_id: int | None = None,
    ) -> dict:
        with self._tx() as cur:
            p = self._project(cur, project)
            if continues_run_id is not None:
                self._run(cur, p, continues_run_id)
            return cur.execute(
                "INSERT INTO runs (workspace_id, project_id, goal, task_ref, dispatch_ref, base_commit, "
                "continues_run_id, actor_kind, actor) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id, status, started_at",
                [p["workspace_id"], p["id"], redact(goal), task_ref, dispatch_ref, base_commit, continues_run_id,
                 self.actor_kind, self.actor],
            ).fetchone()

    def _run(self, cur, p: dict, run_id: int) -> dict:
        run = cur.execute("SELECT * FROM runs WHERE project_id = %s AND id = %s", [p["id"], run_id]).fetchone()
        if not run:
            raise StoreError("NOT_FOUND", f"이 프로젝트에 실행 {run_id}이 없습니다.")
        return run

    def record_event(
        self, project: str, kind: str, title: str, detail: str = "", run_id: int | None = None,
        failure_id: int | None = None, outcome: str | None = None, reproduce: str | None = None,
        data: dict | None = None, idempotency_key: str | None = None,
    ) -> dict:
        if (kind == "verification") != (outcome is not None):
            raise StoreError("INVALID", "outcome(passed/failed)은 verification에만, 그리고 반드시 필요합니다.")
        if kind == "fix" and failure_id is None:
            raise StoreError("INVALID", "fix에는 고친 실패의 failure_id가 필요합니다.")
        if kind == "failure" and not (reproduce or "").strip():
            raise StoreError("INVALID", "failure에는 reproduce가 필요합니다. 명령이 없으면 다시 일으키는 순서를 적으세요.")
        if kind == "ui_change" and not all(isinstance((data or {}).get(k), str) and data[k].strip() for k in ("screen", "after")):
            raise StoreError("INVALID", "ui_change에는 data.screen(화면 이름)과 data.after(바꾼 뒤 화면 파일의 전체 경로)가 필요합니다.")
        target = (data or {}).get("reviews_run_id")
        if target is not None:
            if kind != "verification" or type(target) is not int:
                raise StoreError("INVALID", "data.reviews_run_id는 verification에만 쓰고 확인한 실행의 번호를 넣습니다.")
            if run_id is None or not (reproduce or "").strip():
                raise StoreError("INVALID", "교차 검증에는 내 실행의 run_id와 직접 실행한 확인 방법(reproduce)이 필요합니다.")
        if failure_id is not None and kind not in ("fix", "verification"):
            raise StoreError("INVALID", "failure_id는 fix와 verification에만 씁니다.")
        body = {"kind": kind, "title": redact(title), "detail": redact(detail), "run_id": run_id,
                "parent_id": failure_id, "outcome": outcome, "reproduce": redact(reproduce), "data": redact(data or {})}
        with self._tx() as cur:
            p = self._project(cur, project)
            if idempotency_key:
                cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                            [f"event:{p['id']}:{idempotency_key}"])
                old = cur.execute("SELECT * FROM events WHERE project_id = %s AND idempotency_key = %s",
                                  [p["id"], idempotency_key]).fetchone()
                if old:
                    if any(old[k] != v for k, v in body.items()):
                        raise StoreError("CONFLICT", "같은 idempotency_key로 다른 내용을 보냈습니다.")
                    return {"id": old["id"], "duplicate": True}
            if run_id is not None and self._run(cur, p, run_id)["status"] != "running":
                raise StoreError("CONFLICT", "이미 끝난 실행입니다. 새 실행을 시작하세요.")
            if target is not None:
                mine = self._run(cur, p, run_id)
                if (mine["actor_kind"], mine["actor"]) != (self.actor_kind, self.actor):
                    raise StoreError("INVALID", f"실행 {run_id}은 {mine['actor']}의 실행입니다. 교차 검증은 내 실행에 남깁니다.")
                done = self._run(cur, p, target)
                if (done["actor_kind"], done["actor"]) == (self.actor_kind, self.actor):
                    raise StoreError("INVALID", "자기가 한 실행은 교차 검증할 수 없습니다. 다른 에이전트나 사람이 확인해야 합니다.")
                if done["status"] not in ("succeeded", "unverified"):
                    raise StoreError("CONFLICT", f"실행 {target}은 {done['status']} 상태입니다. 작업을 마친 실행만 교차 검증합니다.")
            if failure_id is not None and not cur.execute(
                "SELECT 1 FROM events WHERE project_id = %s AND id = %s AND kind = 'failure'", [p["id"], failure_id]
            ).fetchone():
                raise StoreError("NOT_FOUND", f"이 프로젝트에 실패 기록 {failure_id}이 없습니다.")
            row = cur.execute(
                "INSERT INTO events (workspace_id, project_id, run_id, parent_id, kind, title, detail, outcome, "
                "reproduce, data, idempotency_key, actor_kind, actor) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
                [p["workspace_id"], p["id"], run_id, failure_id, kind, body["title"], body["detail"], outcome,
                 body["reproduce"], Jsonb(body["data"]), idempotency_key, self.actor_kind, self.actor],
            ).fetchone()
            out = {"id": row["id"], "duplicate": False}
            if kind == "failure" or outcome == "failed" and failure_id is not None:
                out |= self._advice(cur, p, failure_id or row["id"])
            elif target is not None and outcome == "failed":
                out["next"] = "찾은 문제를 하나씩 failure로 기록하라. 그래야 다음 작업자가 get_context에서 본다."
            return out

    @staticmethod
    def _repeats(cur, project_id: int) -> dict[int, Counter]:
        """해결되지 않은 실패마다 에이전트별로 몇 번 겪었는지 센다. 재현 명령이나 제목이 같으면 같은 실패다.

        처음 기록한 실패와, 고친 뒤 다시 실패한 검증을 한 번씩 센다. 사람이 확인하려고 재현한 것은 세지 않는다.
        """
        rows = cur.execute(
            "SELECT f.id, f.title, f.reproduce, e.actor FROM failures f JOIN events e ON e.id = f.id "
            "OR (e.parent_id = f.id AND e.kind = 'verification' AND e.outcome = 'failed') "
            "WHERE f.project_id = %s AND f.state <> 'resolved' AND e.actor_kind = 'agent' ORDER BY e.id", [project_id]).fetchall()
        group: dict[tuple[str, str], Counter] = {}
        out: dict[int, Counter] = {}
        for r in rows:
            keys = [(k, " ".join((r[k] or "").lower().split())) for k in ("reproduce", "title")]
            found = [group[k] for k in keys if k[1] and k in group]
            count = out.get(r["id"]) or (found[0] if found else Counter())
            for other in found:  # 명령으로 묶인 실패와 제목으로 묶인 실패가 이어지면 하나로 합친다
                if other is not count:
                    count.update(other)
                    group = {k: count if c is other else c for k, c in group.items()}
                    out = {i: count if c is other else c for i, c in out.items()}
            count[r["actor"]] += 1
            group |= {k: count for k in keys if k[1]}
            out[r["id"]] = count
        return out

    def _advice(self, cur, p: dict, failure_id: int) -> dict:
        """반복 횟수, 비슷한 실패를 해결한 기록, 다음 행동. 없으면 넣지 않는다."""
        f = cur.execute("SELECT title, reproduce FROM events WHERE id = %s", [failure_id]).fetchone()
        words = list(dict.fromkeys(re.findall(r"\w{2,}", f["title"].lower())))
        past = cur.execute(
            "SELECT p.key AS project, x.id, x.title, x.fix_title, x.fix_detail FROM (SELECT f.*, "
            "(SELECT count(*) FROM unnest(%(w)s::text[]) w WHERE strpos(lower(concat_ws(' ', f.title, f.detail)), w) > 0) AS score "
            "FROM failures f WHERE f.workspace_id = %(ws)s AND f.state = 'resolved' AND f.fix_title IS NOT NULL) x "
            "JOIN projects p ON p.id = x.project_id WHERE x.reproduce = %(r)s OR x.score >= %(min)s "
            "ORDER BY (x.reproduce IS NOT DISTINCT FROM %(r)s) DESC, x.score DESC, x.id DESC LIMIT 3",
            {"w": words, "ws": p["workspace_id"], "r": f["reproduce"], "min": max(2, (len(words) + 1) // 2)}).fetchall()
        out: dict = {"past_fixes": past} if past else {}
        tried = self._repeats(cur, p["id"]).get(failure_id, Counter())
        mine = tried[self.actor]
        if tried.total() < 2:
            return out
        out |= {"times": tried.total(), "tried_by": dict(tried)}
        stuck = [a for a, n in tried.items() if a != self.actor and n >= HAND_OFF]
        if mine >= HAND_OFF:
            out["hand_off"] = True  # Orca 플러그인이 세션 기록에서 이 값을 읽어 다른 에이전트에게 넘긴다
            out["next"] = ("방법을 바꿔도 실패했다. summary에 시도한 방법과 원인을 적고 finish_run을 blocked로 끝내라. "
                           + (f"{', '.join(stuck)}도 막혔으므로 next_step에는 사람이 정할 것을 질문으로 적어라." if stuck
                              else "next_step에는 아직 해 보지 않은 방법을 적어라. 다른 에이전트가 이어받는다."))
        elif mine >= CHANGE_METHOD or stuck:
            out["next"] = "같은 실패가 반복된다. 앞에서 쓴 방법을 다시 쓰지 말고 past_fixes와 이전 기록의 원인을 확인한 뒤 다른 방법을 써라."
        return out

    def finish_run(self, project: str, run_id: int, status: str, summary: str, next_step: str = "") -> dict:
        """실행을 끝낸다. 통과한 검증이 없으면 succeeded로 끝낼 수 없다."""
        if status not in FINAL_STATUSES:
            raise StoreError("INVALID", f"status는 {', '.join(FINAL_STATUSES)} 중 하나입니다.")
        if not summary.strip():
            raise StoreError("INVALID", "summary가 필요합니다.")
        if status in ("blocked", "handed_off", "failed") and not next_step.strip():
            raise StoreError("INVALID", f"{status}로 끝낼 때는 다음에 할 일(next_step)이 필요합니다.")
        with self._tx() as cur:
            p = self._project(cur, project)
            if self._run(cur, p, run_id)["status"] != "running":
                raise StoreError("CONFLICT", "이미 끝난 실행입니다.")
            if status == "succeeded":
                # 남의 실행을 확인한 결과는 내가 바꾼 것의 근거가 아니다. 확인만 한 실행에서만 센다
                last = cur.execute("SELECT e.outcome FROM events e JOIN runs r ON r.id = e.run_id WHERE r.id = %s AND e.kind = 'verification' "
                                   f"AND (NOT e.data ? 'reviews_run_id' OR NOT {WORKED}) "
                                   "ORDER BY e.id DESC LIMIT 1", [run_id]).fetchone()
                if not last or last["outcome"] != "passed":
                    raise StoreError("INCOMPLETE", "마지막 검증이 통과하지 않았습니다. 검증을 기록하거나 unverified로 끝내세요.")
                left = cur.execute("SELECT id FROM failures WHERE run_id = %s AND state <> 'resolved'", [run_id]).fetchall()
                if left:
                    ids = ", ".join(str(r["id"]) for r in left)
                    raise StoreError("INCOMPLETE", f"이 실행의 실패 {ids}이 검증된 해결 상태가 아닙니다.")
            return cur.execute(
                "UPDATE runs SET status = %s, summary = %s, next_step = %s, ended_at = now() WHERE id = %s "
                "RETURNING id, status, ended_at",
                [status, redact(summary), redact(next_step), run_id],
            ).fetchone()

    # --- 조회 ---

    def check_handoff(self, project: str, task_ref: str) -> dict:
        """한 에이전트가 넘긴 실행을 다른 에이전트가 이어받아 끝냈는지 확인한다."""
        with self._tx() as cur:
            p = self._project(cur, project)
            rows = cur.execute(
                "SELECT b.id AS run_id, a.id AS from_run_id, a.actor AS from_actor, b.actor AS to_actor, "
                "a.status AS from_status, b.status AS to_status FROM runs b JOIN runs a ON a.id = b.continues_run_id "
                "WHERE b.project_id = %s AND b.task_ref = %s AND a.task_ref = b.task_ref ORDER BY b.id",
                [p["id"], task_ref]).fetchall()
            for r in rows:
                r["passed"] = (r["from_actor"] != r["to_actor"] and r["from_status"] == "handed_off"
                               and r["to_status"] == "succeeded")
            return {"task_ref": task_ref, "passed": any(r["passed"] for r in rows), "handoffs": rows}

    def get_context(self, project: str, task_ref: str | None = None, limit: int = 10) -> dict:
        """작업을 시작하거나 넘겨받을 때 필요한 기록을 한 번에 돌려준다."""
        limit = max(1, min(limit, 50))
        with self._tx() as cur:
            p = self._project(cur, project)
            cols = ("i.key, i.kind, r.revision, r.title, r.content, r.rationale, r.alternatives, r.source, "
                    "r.actor_kind AS proposed_by_kind, r.actor AS proposed_by")
            confirmed = cur.execute(
                f"SELECT {cols} FROM items i JOIN item_revisions r ON r.item_id = i.id AND r.revision = i.confirmed_revision "
                "WHERE i.project_id = %s AND r.action = 'set' ORDER BY i.kind, i.key", [p["id"]]).fetchall()
            pending = cur.execute(
                f"SELECT {cols}, r.action, i.confirmed_revision FROM items i JOIN item_revisions r ON r.item_id = i.id "
                "LEFT JOIN approvals a ON a.item_id = r.item_id AND a.revision = r.revision "
                "WHERE i.project_id = %s AND a.item_id IS NULL AND r.revision > coalesce(i.confirmed_revision, 0) "
                "ORDER BY i.key, r.revision", [p["id"]]).fetchall()
            rejected = cur.execute(
                "SELECT i.key, i.kind, r.revision, r.title, r.content, a.reason, a.decided_at FROM approvals a "
                "JOIN items i ON i.id = a.item_id JOIN item_revisions r ON r.item_id = a.item_id AND r.revision = a.revision "
                "WHERE i.project_id = %s AND a.decision = 'rejected' ORDER BY a.decided_at DESC LIMIT %s", [p["id"], limit]).fetchall()
            fcols = "id, title, detail, reproduce, state, fix_title, fix_detail, created_at"
            unresolved = cur.execute(
                f"SELECT {fcols} FROM failures WHERE project_id = %s AND state <> 'resolved' ORDER BY id DESC LIMIT %s",
                [p["id"], limit]).fetchall()
            repeats = self._repeats(cur, p["id"])
            for f in unresolved:
                if repeats.get(f["id"], Counter()).total() > 1:
                    f |= {"times": repeats[f["id"]].total(), "tried_by": dict(repeats[f["id"]])}
            unresolved_total = cur.execute(
                "SELECT count(*) AS n FROM failures WHERE project_id = %s AND state <> 'resolved'", [p["id"]]
            ).fetchone()["n"]
            resolved = cur.execute(
                f"SELECT {fcols} FROM failures WHERE project_id = %s AND state = 'resolved' ORDER BY id DESC LIMIT %s",
                [p["id"], limit]).fetchall()
            runs = cur.execute(
                "SELECT r.id, r.goal, r.task_ref, r.dispatch_ref, r.base_commit, r.continues_run_id, r.status, r.summary, r.next_step, "
                f"r.actor, r.started_at, r.ended_at, v.review, v.reviewed_by FROM runs r {REVIEW}WHERE r.project_id = %(p)s "
                "AND (%(t)s::text IS NULL OR r.task_ref = %(t)s) ORDER BY r.id DESC LIMIT %(n)s",
                {"p": p["id"], "t": task_ref, "n": limit}).fetchall()
            # 이어서 한 실행이 있으면 마지막 것만, 남을 확인하기만 한 실행은 빼고 보여 준다
            to_review = cur.execute(
                f"SELECT r.id, r.goal, r.task_ref, r.base_commit, r.status, r.summary, r.actor FROM runs r {REVIEW}"
                "WHERE r.project_id = %(p)s AND (%(t)s::text IS NULL OR r.task_ref = %(t)s) AND r.status IN ('succeeded', 'unverified') "
                "AND v.review IS NULL AND (r.actor_kind, r.actor) <> (%(k)s, %(a)s) "
                "AND NOT EXISTS (SELECT 1 FROM runs n WHERE n.continues_run_id = r.id) "
                f"AND ({WORKED} OR NOT EXISTS (SELECT 1 FROM events e WHERE e.run_id = r.id AND e.data ? 'reviews_run_id')) ORDER BY r.id DESC LIMIT 5",
                {"p": p["id"], "t": task_ref, "k": self.actor_kind, "a": self.actor}).fetchall()
            recent = cur.execute(
                "SELECT id, run_id, kind, title, outcome, actor, created_at FROM events WHERE project_id = %(p)s "
                "AND (%(t)s::text IS NULL OR run_id IN (SELECT id FROM runs WHERE project_id = %(p)s AND task_ref = %(t)s)) "
                "ORDER BY id DESC LIMIT %(n)s", {"p": p["id"], "t": task_ref, "n": limit}).fetchall()
            roadmap = cur.execute("SELECT public.project_roadmap(%s) AS doc", [project]).fetchone()["doc"]
            if roadmap:
                status = progress(roadmap, datetime.now(SEOUL).date())
                roadmap = {k: status[k] for k in ("project_id", "run_id", "status", "paused", "total", "done", "blocked")}
                roadmap["next"] = [t for t in status["tasks"] if t["id"] in status["next"]]
            quality = coverage(cur.execute("SELECT public.project_evaluation(%s) AS doc", [project]).fetchone()["doc"])
            if quality:
                quality = {k: quality[k] for k in ("run_id", "verdict", "summary", "gaps")}
            sources = cur.execute("SELECT area, key, name FROM public.sources WHERE workspace_id = %s ORDER BY area, key",
                                  [p["workspace_id"]]).fetchall()
            return {"project": {k: p[k] for k in ("key", "name", "kind", "repo_url")}, "task_ref": task_ref,
                    "roadmap": roadmap, "quality": quality, "sources": sources,
                    "confirmed": confirmed, "pending": pending, "rejected": rejected, "unresolved_failures": unresolved,
                    "unresolved_total": unresolved_total, "resolved_failures": resolved, "runs": runs, "to_review": to_review,
                    "recent_events": recent}

    def search(self, query: str, project: str | None = None, limit: int = 20) -> list[dict]:
        """작업 공간 안의 모든 프로젝트에서 단어를 모두 포함하는 기록을 찾는다."""
        words = query.split()
        if not words:
            raise StoreError("INVALID", "검색어가 필요합니다.")
        likes = ["%" + w.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%" for w in words]
        with self._tx() as cur:
            ws = self._workspace(cur)
            pid = self._project(cur, project)["id"] if project else None
            return cur.execute(
                "SELECT p.key AS project, x.* FROM ("
                " SELECT e.project_id, 'event' AS type, e.id::text AS ref, e.kind, e.title, e.detail, "
                "  coalesce(f.state, e.outcome) AS state, e.created_at "
                "  FROM events e LEFT JOIN failures f ON f.id = e.id WHERE e.workspace_id = %(w)s"
                " UNION ALL"
                " SELECT i.project_id, 'item', i.key || '@' || r.revision, i.kind, r.title, "
                "  concat_ws(E'\\n', r.content, r.rationale), "
                "  CASE WHEN i.confirmed_revision = r.revision THEN 'confirmed' WHEN a.decision = 'approved' THEN 'superseded' "
                "  ELSE coalesce(a.decision, 'proposed') END, r.created_at "
                "  FROM items i JOIN item_revisions r ON r.item_id = i.id "
                "  LEFT JOIN approvals a ON a.item_id = r.item_id AND a.revision = r.revision WHERE i.workspace_id = %(w)s"
                ") x JOIN projects p ON p.id = x.project_id "
                "WHERE (%(p)s::bigint IS NULL OR x.project_id = %(p)s) "
                "AND concat_ws(E'\\n', x.title, x.detail) ILIKE ALL (%(q)s) ORDER BY x.created_at DESC LIMIT %(n)s",
                {"w": ws["id"], "p": pid, "q": likes, "n": max(1, min(limit, 100))}).fetchall()

    def knowledge_gaps(self) -> list[dict]:
        """개발 중 모르는 것으로 기록한 개념. Curio 학습 주제 후보다."""
        with self._tx() as cur:
            ws = self._workspace(cur)
            return cur.execute(
                "SELECT p.key AS project, e.id, e.title, e.detail, e.created_at FROM events e JOIN projects p "
                "ON p.id = e.project_id WHERE e.workspace_id = %s AND e.kind = 'knowledge_gap' ORDER BY e.id DESC",
                [ws["id"]]).fetchall()

    def get_failure(self, project: str, failure_id: int) -> dict:
        with self._tx() as cur:
            p = self._project(cur, project)
            row = cur.execute("SELECT * FROM failures WHERE project_id = %s AND id = %s", [p["id"], failure_id]).fetchone()
            if not row:
                raise StoreError("NOT_FOUND", f"이 프로젝트에 실패 기록 {failure_id}이 없습니다.")
            return row
