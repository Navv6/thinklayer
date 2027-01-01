"""조회와 계산. 값이 없으면 0으로 채우지 않고 None과 이유를 돌려준다."""

import csv
import io
from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from ..store import REVIEW, StoreError
from . import ai_review, performance, plan
from .core import CLOSED, DEFAULTS, NEXT, PASSED, Studio, jsonable

SEOUL = ZoneInfo(DEFAULTS["timezone"])
H = 3600


def hours(sec: float) -> float:
    return round(sec / H, 2)


def local(d: date, minute: int = 0) -> datetime:
    return datetime.combine(d, time(), SEOUL) + timedelta(minutes=minute)


def seconds(row: dict, start: datetime | None = None, end: datetime | None = None) -> float:
    a = max(row["started_at"], start) if start else row["started_at"]
    b = row["ended_at"] or datetime.now(UTC)
    b = min(b, end) if end else b
    return max(0.0, (b - a).total_seconds())


def subtract(base: list[tuple[int, int]], cut: list[tuple[int, int]]) -> list[tuple[int, int]]:
    merged: list[list[int]] = []
    for a, b in sorted(base):
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    out = [(a, b) for a, b in merged]
    for ca, cb in cut:
        out = [p for a, b in out for p in ((a, min(b, ca)), (max(a, cb), b)) if p[0] < p[1]]
    return out


class Week:
    """주간 시간표에서 하루의 가용시간을 구한다."""

    def __init__(self, blocks: list[dict]):
        self.blocks = blocks

    def day(self, d: date) -> list[dict]:
        return [b for b in self.blocks if b["on_date"] == d or (b["dow"] is not None and b["dow"] == d.weekday())]

    def free(self, d: date) -> list[tuple[int, int]]:
        rows = self.day(d)
        return subtract([(b["start_min"], b["end_min"]) for b in rows if b["kind"] == "available"],
                        [(b["start_min"], b["end_min"]) for b in rows if b["kind"] != "available"])

    def free_hours(self, start: datetime, end: datetime) -> float:
        total, d = 0.0, start.astimezone(SEOUL).date()
        while local(d) < end:
            for a, b in self.free(d):
                total += max(0.0, (min(local(d, b), end) - max(local(d, a), start)).total_seconds())
            d += timedelta(days=1)
        return hours(total)

    def work_overlap(self, at: datetime, minutes: int) -> int:
        d, end, total = at.astimezone(SEOUL).date(), at + timedelta(minutes=minutes), 0.0
        for day in (d, d + timedelta(days=1)):
            for b in self.day(day):
                if b["kind"] == "work":
                    total += max(0.0, (min(local(day, b["end_min"]), end) - max(local(day, b["start_min"]), at)).total_seconds())
        return round(total / 60)

    def is_work(self, at: datetime) -> bool:
        t = at.astimezone(SEOUL)
        m = t.hour * 60 + t.minute
        return any(b["kind"] == "work" and b["start_min"] <= m < b["end_min"] for b in self.day(t.date()))


def month_range(month: str) -> tuple[datetime, datetime]:
    try:
        first = date.fromisoformat(f"{month}-01")
    except ValueError:
        raise StoreError("INVALID", "월은 2027-01처럼 적습니다.") from None
    return local(first), local((first + timedelta(days=32)).replace(day=1))


class Report:
    def __init__(self, studio: Studio):
        self.s = studio

    def _all(self, cur, table: str, order: str = "id") -> list[dict]:
        return cur.execute(f"SELECT * FROM studio.{table} ORDER BY {order}").fetchall()

    def _turns(self, cur) -> list[dict]:
        """자동으로 모은 에이전트 실행. 그때 진행하던 Studio 실행에 붙이고, 연결하지 않은 프로젝트는 run_id가 없다."""
        return cur.execute(
            "SELECT t.agent, t.session_id, t.model, t.started_at, t.ended_at, t.result, t.run_ids, 0 AS wait_minutes, e.key AS engine_key, "
            "e.name AS engine_name, (SELECT r.id FROM studio.runs r JOIN studio.projects p ON p.id = r.project_id WHERE p.workspace_id = e.workspace_id "
            "AND p.engine_key = e.key AND NOT r.is_demo ORDER BY r.created_at <= t.started_at DESC, "
            "abs(extract(epoch FROM t.started_at - r.created_at)), r.id LIMIT 1) AS run_id "
            "FROM studio.agent_turns t JOIN public.projects e ON e.id = t.project_id JOIN public.workspaces w ON w.id = t.workspace_id "
            "WHERE w.key = %s ORDER BY t.started_at", [self.s.workspace]).fetchall()

    @staticmethod
    def _collected(cur, turns: list[dict]) -> list[dict]:
        """구간을 대화별로 묶고 그 대화가 남긴 ThinkLayer 실행을 붙인다. 최근 것이 먼저다."""
        runs = {r["id"]: r for r in cur.execute(
            "SELECT r.id, r.goal, r.status, r.summary, r.next_step, r.task_ref, EXISTS (SELECT 1 FROM public.runs n WHERE n.continues_run_id = r.id) AS continued, "
            f"v.review, v.reviewed_by, v.review_title FROM public.runs r {REVIEW}WHERE r.id = ANY(%s)", [[n for t in turns for n in t["run_ids"]]])}
        groups: dict[tuple, list[dict]] = defaultdict(list)
        for t in turns:
            groups[t["agent"], t["session_id"], t["run_id"]].append(t)
        out = []
        for (agent, session_id, run_id), ts in groups.items():
            records, last = [runs[n] for t in ts for n in t["run_ids"]], ts[-1]
            result, final = last["result"], records[-1] if records else None
            if result == "limit" and final and final["continued"]:
                result = "handed_off"
            elif result == "done" and not final:
                result = "unrecorded"
            elif result != "running" and final and not final["continued"] and final["status"] in ("blocked", "failed"):
                result = final["status"]
            elif result == "done" and not final["continued"] and final["status"] in ("unverified", "running"):  # 대화가 끝났다고 작업이 끝난 것은 아니다
                result = "unverified" if final["status"] == "unverified" else "open"
            out.append({"agent": agent, "session_id": session_id, "run_id": run_id, "model": last["model"], "started_at": ts[0]["started_at"],
                        "ended_at": last["ended_at"], "hours": hours(sum(seconds(t) for t in ts)), "turns": len(ts), "result": result, "records": records})
        return sorted(out, key=lambda x: x["ended_at"], reverse=True)

    def _screens(self, cur, engine_key: str | None) -> list[dict]:
        """화면을 바꾼 기록. 바꾸기 전 화면을 주지 않았으면 같은 화면과 크기의 직전 결과를 쓴다."""
        if not engine_key:
            return []
        rows = cur.execute(
            "SELECT e.id, e.title, e.detail, e.actor, e.created_at, e.data->>'screen' AS screen, coalesce(e.data->>'size', '') AS size, "
            "e.data ? 'before' AS has_before, b.id AS before, a.id AS after FROM public.events e JOIN public.projects p ON p.id = e.project_id "
            "JOIN public.workspaces w ON w.id = p.workspace_id LEFT JOIN studio.screens b ON b.event_id = e.id AND b.side = 'before' "
            "LEFT JOIN studio.screens a ON a.event_id = e.id AND a.side = 'after' WHERE w.key = %s AND p.key = %s AND e.kind = 'ui_change' "
            "ORDER BY e.id", [self.s.workspace, engine_key]).fetchall()
        latest: dict[tuple, int] = {}
        for r in rows:
            if not r.pop("has_before"):
                r["before"] = latest.get((r["screen"], r["size"]))
            latest[r["screen"], r["size"]] = r["after"]  # 직전 화면을 읽지 못했으면 더 오래된 화면과 비교하지 않는다
        return rows[::-1][:50]

    def _week(self, cur) -> Week:
        return Week(self._all(cur, "availability"))

    # --- 실행별 실측 ---

    def metrics(self, cur, runs: list[dict], week: Week) -> dict[int, dict]:
        ids = [r["id"] for r in runs]

        def rows(table):
            by = defaultdict(list)
            for x in cur.execute(f"SELECT * FROM studio.{table} WHERE run_id = ANY(%s)", [ids]):
                by[x["run_id"]].append(x)
            return by
        entries, sessions, costs, touches, holds, tasks = map(
            rows, ("time_entries", "sessions", "costs", "interventions", "holds", "tasks"))
        for t in self._turns(cur):
            if t["run_id"] in ids:
                sessions[t["run_id"]].append(t)
        checks = {r["run_id"]: r for r in cur.execute(
            "SELECT t.run_id, count(*) AS total, count(*) FILTER (WHERE l.result = 'pass') AS passed FROM studio.tests t "
            "LEFT JOIN LATERAL (SELECT result FROM studio.test_results WHERE test_id = t.id ORDER BY id DESC LIMIT 1) l ON true "
            "WHERE t.required AND t.run_id = ANY(%s) GROUP BY t.run_id", [ids])}
        out = {}
        for r in runs:
            by_cat: dict[str, float] = defaultdict(float)
            for e in entries[r["id"]]:
                by_cat[e["category"]] += seconds(e)
            direct = sum(by_cat.values())
            known = [c for c in costs[r["id"]] if c["amount_krw"] is not None]
            done = r["ended_at"] or datetime.now(UTC)
            t = tasks[r["id"]]
            m = {
                "direct_hours": hours(direct), "by_category": {k: hours(v) for k, v in by_cat.items()},
                "agent_hours": hours(sum(seconds(s) - s["wait_minutes"] * 60 for s in sessions[r["id"]])),
                "elapsed_hours": hours((done - r["started_at"]).total_seconds()) if r["started_at"] else None,
                "wait_hours": hours(sum(seconds(h) for h in holds[r["id"]] if h["kind"] == "customer_wait")),
                "paused_hours": hours(sum(seconds(h) for h in holds[r["id"]] if h["kind"] == "paused")),
                "cost_actual": sum(c["amount_krw"] for c in known if c["basis"] == "actual"),
                "cost_estimate": sum(c["amount_krw"] for c in known if c["basis"] == "estimate"),
                "cost_unknown": len(costs[r["id"]]) - len(known), "cost_count": len(costs[r["id"]]),
                "interventions": {k: sum(i["kind"] == k for i in touches[r["id"]]) for k in ("approval", "question", "recovery")},
                "intervention_minutes": sum(i["minutes"] for i in touches[r["id"]]),
                "work_minutes": sum(week.work_overlap(i["happened_at"], i["minutes"]) for i in touches[r["id"]]),
                "work_touches": sum(week.is_work(i["happened_at"]) for i in touches[r["id"]]),
                "checks_passed": checks.get(r["id"], {}).get("passed", 0), "checks_total": checks.get(r["id"], {}).get("total", 0),
                "blocked": [x["blocked_reason"] for x in t if x["status"] == "blocked"],
                "tasks_done": sum(x["status"] == "done" for x in t), "tasks_total": len(t),
                "hourly_krw": None,
            }
            if r["status"] in ("accepted", "retro") and r["contract_krw"] is not None and direct > 0:
                m["hourly_krw"] = round(r["contract_krw"] / (direct / H))
            m["risks"] = self._risks(r, m)
            out[r["id"]] = m
        return out

    @staticmethod
    def _risks(r: dict, m: dict) -> list[str]:
        if r["status"] in CLOSED:
            return []
        out, now, h = [], datetime.now(UTC), m["direct_hours"]
        if r["cap_hours"] is not None and h > r["cap_hours"]:
            out.append("직접시간 상한 초과")
        elif r["target_hours"] and h > float(r["target_hours"]) * 0.8:
            out.append("목표 시간 초과" if h > r["target_hours"] else "목표 시간의 80% 사용")
        if r["budget_krw"] is not None and m["cost_actual"] + m["cost_estimate"] > r["budget_krw"]:
            out.append("예산 초과")
        if r["due_at"] and not r["delivered_at"]:
            left = r["due_at"] - now
            if left < timedelta(days=3):
                out.append("마감 지남" if left < timedelta() else "마감 3일 이내")
        return out

    def saving(self, cur, run: dict, base: dict | None, m: dict, mb: dict | None) -> dict:
        """대조군 직접시간 − 대상 직접시간. 같은 기준을 통과한 실행끼리만 계산한다."""
        if not base:
            return {"hours": None, "reason": "비교 기준이 없습니다."}
        why = self._incomparable(cur, run, base)
        return {"hours": None, "reason": " / ".join(why)} if why else {"hours": round(mb["direct_hours"] - m["direct_hours"], 2), "reason": ""}

    def _incomparable(self, cur, a: dict, b: dict) -> list[str]:
        out = []
        for r in (a, b):
            if r["is_demo"]:
                return ["데모는 비교하지 않습니다."]
            if r["blind"] == "unblinded":
                out.append(f"{r['label']}: 비블라인드")
            if r["status"] not in PASSED:
                out.append(f"{r['label']}: 검수를 통과하지 않음")
        if a["task_key"] != b["task_key"]:
            out.append("다른 과제")
        elif (a["scenario_version"], a["seed"]) != (b["scenario_version"], b["seed"]):
            out.append("시나리오 버전이나 데이터가 다름")
        elif self._scope(cur, a) != self._scope(cur, b):
            out.append("합의한 범위가 다름")
        return out

    @staticmethod
    def _scope(cur, r: dict):
        """시나리오는 정답과 추가 합의 내용이 범위를 정한다. 그 밖에는 범위 안 요구사항 제목을 비교한다."""
        if r["scenario_key"]:
            return sorted(x["title"] for x in cur.execute(
                "SELECT title FROM studio.changes WHERE run_id = %s AND status = 'agreed'", [r["id"]]))
        return sorted(x["title"].strip() for x in cur.execute(
            "SELECT title FROM studio.requirements WHERE run_id = %s AND scope = 'in' AND required", [r["id"]]))

    # --- 화면 ---

    def session(self) -> dict:
        with self.s.tx() as cur:
            return {"settings": self.s.settings(cur), "timer": self.s.timer(cur), "now": datetime.now(UTC),
                    "inbox_count": len(self.s.inbox()), "engine_projects": cur.execute(
                        "SELECT p.key, p.name FROM public.projects p JOIN public.workspaces w ON w.id = p.workspace_id WHERE w.key = %s ORDER BY p.name",
                        [self.s.workspace]).fetchall(),
                    "has_demo": bool(cur.execute("SELECT 1 FROM studio.projects WHERE is_demo LIMIT 1").fetchone())}

    def _runs(self, cur, show: str = "real") -> list[dict]:
        where = {"real": "NOT r.is_demo", "internal": "NOT r.is_demo AND p.kind = 'internal'",
                 "simulation": "NOT r.is_demo AND p.kind = 'simulation'", "demo": "r.is_demo", "any": "true"}.get(show)
        if not where:
            raise StoreError("INVALID", "필터가 올바르지 않습니다.")
        return cur.execute(f"SELECT r.*, p.title AS project_title, p.goal, p.kind, p.engine_key FROM studio.runs r JOIN studio.projects p "
                           f"ON p.id = r.project_id WHERE {where} ORDER BY r.id DESC").fetchall()

    def projects(self, show: str) -> list[dict]:
        with self.s.tx() as cur:
            runs = self._runs(cur, show)
            m = self.metrics(cur, runs, self._week(cur))
            return [{**self._brief(r), **{k: m[r["id"]][k] for k in ("direct_hours", "risks", "blocked", "checks_passed", "checks_total",
                                                                       "tasks_done", "tasks_total", "hourly_krw")}} for r in runs]

    @staticmethod
    def _brief(r: dict) -> dict:
        return {k: r[k] for k in ("id", "project_id", "project_title", "goal", "kind", "label", "env", "status", "paused", "is_demo", "due_at",
                                  "started_at", "accepted_at", "ended_at", "created_at", "target_hours", "cap_hours", "contract_krw", "scenario_key",
                                  "scenario_version", "seed", "persona", "blind", "representative", "close_reason", "task_key", "baseline_run_id",
                                  "prior_exposure")}

    def project(self, project_id: int, run_id: int | None) -> dict:
        with self.s.tx() as cur:
            runs = [r for r in self._runs(cur, "any") if r["project_id"] == project_id]
            if not runs or not cur.execute("SELECT 1 FROM studio.projects WHERE id=%s AND workspace_id=%s",
                                           [project_id, self.s.ws(cur)]).fetchone():
                raise StoreError("NOT_FOUND", "프로젝트가 없습니다.")
            run = next((r for r in runs if r["id"] == run_id), runs[0])
            week, rid = self._week(cur), run["id"]
            base = next((r for r in runs if r["id"] == run["baseline_run_id"]), None) or (
                self.s.run(cur, run["baseline_run_id"], lock=False) if run["baseline_run_id"] else None)
            m = self.metrics(cur, [run, *([base] if base else [])], week)
            sim_on = self.s.settings(cur)["simulation_enabled"]

            def rows(table, cols="*", order="id"):
                return cur.execute(f"SELECT {cols} FROM studio.{table} WHERE run_id = %s ORDER BY {order}", [rid]).fetchall()
            tests = rows("tests")
            results = defaultdict(list)
            for x in cur.execute("SELECT x.* FROM studio.test_results x JOIN studio.tests t ON t.id = x.test_id WHERE t.run_id = %s ORDER BY x.id DESC", [rid]):
                results[x["test_id"]].append(x)
            peers = cur.execute("SELECT r.id, r.label, p.title AS project_title FROM studio.runs r JOIN studio.projects p ON p.id = r.project_id "
                                "WHERE r.task_key = %s AND r.id <> %s AND NOT r.is_demo ORDER BY r.id", [run["task_key"], rid]).fetchall()
            readonly = ("데모는 읽기 전용입니다." if run["is_demo"] else
                        "모의 외주 실험이 꺼져 있습니다." if run["kind"] == "simulation" and not sim_on else
                        "일시정지 중입니다." if run["paused"] else "")
            can_review_plan = not readonly
            initial = plan.read(cur, rid)
            if initial:
                initial["ai"] = ai_review.state(cur, rid, run, initial)[0]
            if not readonly and run["status"] in CLOSED:
                readonly = "끝난 실행입니다."
            return {
                "run": run, "runs": [self._brief(r) for r in runs], "peers": peers, "metrics": m[rid], "readonly": readonly,
                "next": [] if readonly and run["status"] != "accepted" else NEXT.get(run["kind"], {}).get(run["status"], ()),
                "gates": self.s.gates(cur, run) if run["status"] in ("verify", "deliver") else [],
                "saving": self.saving(cur, run, base, m[rid], base and m[base["id"]]),
                "event_no": self.s.event_no(cur, rid), "waiting_reply": bool(cur.execute(
                    "SELECT 1 FROM studio.sim_events WHERE run_id = %s AND fired_at IS NULL AND key LIKE '%%reply:%%'", [rid]).fetchone()),
                "messages": rows("messages"), "requirements": rows("requirements"), "baselines": rows("baselines", order="version DESC"),
                "changes": rows("changes"), "tasks": rows("tasks"), "sessions": rows("sessions", order="started_at DESC"),
                "collected": self._collected(cur, [t for t in self._turns(cur) if t["run_id"] == rid]), "screens": self._screens(cur, run["engine_key"]),
                "interventions": [{**i, "work": week.is_work(i["happened_at"])} for i in rows("interventions", order="happened_at DESC")],
                "decisions": rows("decisions", order="id DESC"), "costs": rows("costs", order="incurred_on DESC, id DESC"),
                "tests": [{**t, "results": results[t["id"]]} for t in tests],
                "artifacts": rows("artifacts", "id, version, name, kind, sha256, note, created_at, length(content) AS size, "
                                  "CASE WHEN kind = 'reference' THEN content END AS reference", "version DESC"),
                "evaluations": rows("evaluations", order="id DESC"), "reviews": rows("reviews", order="id DESC"),
                "times": rows("time_entries", order="started_at DESC"),
                "holds": [h["kind"] for h in rows("holds") if h["ended_at"] is None],
                "plan": initial, "can_review_plan": can_review_plan,
                "activity": rows("audit_log", order="id DESC LIMIT 60"),
                "scenario": self._public(run),
            }

    @staticmethod
    def _public(run: dict) -> dict | None:
        if not run["scenario_key"]:
            return None
        from . import sim
        return sim.scenario(run).PUBLIC

    def home(self, show: str, period: str) -> dict:
        now = datetime.now(UTC)
        today = now.astimezone(SEOUL).date()
        start_day = {"week": today - timedelta(days=today.weekday()), "month": today.replace(day=1), "30d": today - timedelta(days=29)}.get(period)
        if not start_day:
            raise StoreError("INVALID", "기간이 올바르지 않습니다.")
        with self.s.tx() as cur:
            self.s.post_fixed(cur)
            week, settings = self._week(cur), self.s.settings(cur)
            runs = self._runs(cur, show)
            ids = {r["id"] for r in runs}
            m = self.metrics(cur, runs, week)
            demo = show == "demo"
            entries = [e for e in self._all(cur, "time_entries") if e["is_demo"] == demo and (e["run_id"] in ids or (e["run_id"] is None and show in ("real", "demo")))]
            sessions = [x for x in self._all(cur, "sessions") if x["run_id"] in ids]
            turns = [t for t in self._turns(cur) if t["run_id"] in ids or (t["run_id"] is None and show == "real")]
            costs = [c for c in self._costs(cur) if c["run_id"] in ids or (c["run_id"] is None and show == "real")]
            days = []
            for i in range((today - start_day).days + 1):
                d = start_day + timedelta(days=i)
                a, b = local(d), local(d + timedelta(days=1))
                days.append({"date": d, "direct": hours(sum(seconds(e, a, b) for e in entries)),
                             "agent": hours(sum(self._agent_seconds(x, a, b) for x in [*sessions, *turns])),
                             "cost": sum(c["amount_krw"] or 0 for c in costs if c["incurred_on"] == d)})
            since = local(start_day)
            in_period = [c for c in costs if start_day <= c["incurred_on"] <= today]
            savings = []
            by_id = {r["id"]: r for r in runs}
            for r in runs:
                if r["status"] in PASSED and r["ended_at"] >= since and r["baseline_run_id"] in by_id:
                    b = by_id[r["baseline_run_id"]]
                    s = self.saving(cur, r, b, m[r["id"]], m[b["id"]])
                    if s["hours"] is not None:
                        savings.append(s["hours"])
            active = [r for r in runs if r["status"] not in CLOSED]
            tasks = cur.execute("SELECT t.*, p.title AS project_title, r.project_id FROM studio.tasks t JOIN studio.runs r ON r.id = t.run_id "
                                "JOIN studio.projects p ON p.id = r.project_id WHERE t.run_id = ANY(%s) AND (t.status = 'blocked' OR (t.status <> 'done' AND t.due_date <= %s)) AND r.status <> ALL(%s) "
                                "ORDER BY t.due_date NULLS LAST, t.id", [list(ids), today, list(CLOSED)]).fetchall()
            fails = cur.execute(
                "SELECT x.id, x.actual, x.created_at, t.title, t.run_id, r.project_id, p.title AS project_title FROM studio.test_results x "
                "JOIN studio.tests t ON t.id = x.test_id JOIN studio.runs r ON r.id = t.run_id JOIN studio.projects p ON p.id = r.project_id "
                "WHERE x.result = 'fail' AND NOT EXISTS (SELECT 1 FROM studio.test_results n WHERE n.test_id = x.test_id AND n.id > x.id) AND t.run_id = ANY(%s) AND r.status <> ALL(%s) ORDER BY x.id DESC", [list(ids), list(CLOSED)]).fetchall()
            inbox = [x for x in self.s.inbox(demo) if (x["type"] == "proposal" and show == "real") or (x["type"] != "proposal" and (
                x["run_id"] if x["type"] == "change" else x["id"]) in ids)]
            def night(x):
                return x["ended_at"] > local(today) - timedelta(hours=2) and x["started_at"] < local(today, 9 * 60)
            nights = [{**x, "project_id": by_id[x["run_id"]]["project_id"], "project_title": by_id[x["run_id"]]["project_title"]}
                      for x in [*filter(night, sessions), *self._collected(cur, [t for t in turns if t["run_id"] and night(t)])]]
            unlinked = {t["engine_key"]: t["engine_name"] for t in turns if t["run_id"] is None}
            return {
                "days": days, "direct_hours": round(sum(d["direct"] for d in days), 2), "agent_hours": round(sum(d["agent"] for d in days), 2),
                "saved_hours": round(sum(savings), 2) if savings else None, "saved_count": len(savings),
                "available_hours": week.free_hours(since, now), "available_set": any(b["kind"] == "available" for b in week.blocks),
                "cost_actual": sum(c["amount_krw"] or 0 for c in in_period if c["basis"] == "actual"),
                "cost_estimate": sum(c["amount_krw"] or 0 for c in in_period if c["basis"] == "estimate"),
                "cost_unknown": sum(c["amount_krw"] is None for c in in_period), "cost_count": len(in_period),
                # 예산은 월 단위라 고른 기간과 관계없이 이번 달 비용과 비교한다
                "month_cost": sum(c["amount_krw"] or 0 for c in costs if today.replace(day=1) <= c["incurred_on"] <= today),
                "budget_krw": settings["budget_krw"], "virtual": self._virtual(cur, runs, settings, week) if show in ("simulation", "demo") else None,
                "projects": [{**self._brief(r), **{k: m[r["id"]][k] for k in ("direct_hours", "risks", "blocked", "checks_passed", "checks_total")}} for r in active],
                "inbox": inbox, "today": self._day(week, today), "tasks": [t for t in tasks if t["status"] != "blocked"], "blocked": [t for t in tasks if t["status"] == "blocked"],
                "failures": fails, "nights": nights, "unlinked": [{"key": k, "name": v} for k, v in unlinked.items()],
            }

    @staticmethod
    def _agent_seconds(x: dict, a: datetime, b: datetime) -> float:
        """대기 시간은 세션 전체에 고르게 있었다고 보고 날짜별로 나눈다."""
        full = seconds(x)
        return seconds(x, a, b) * (1 - x["wait_minutes"] * 60 / full) if full else 0

    @staticmethod
    def _day(week: Week, d: date) -> dict:
        return {"date": d, "blocks": sorted(week.day(d), key=lambda b: b["start_min"]), "free": week.free(d),
                "hours": round(sum(b - a for a, b in week.free(d)) / 60, 2)}

    def _virtual(self, cur, runs: list[dict], settings: dict, week: Week, month: str | None = None) -> dict:
        now = datetime.now(UTC)
        a, b = month_range(month or now.astimezone(SEOUL).strftime("%Y-%m"))
        won = [r for r in runs if (r["representative"] or r["is_demo"]) and r["accepted_at"] and a <= r["accepted_at"] < b]
        amount, target = sum(r["contract_krw"] or 0 for r in won), settings["monthly_target_krw"]
        left = week.free_hours(max(now, a), b) if b > now else 0
        full = week.free_hours(a, b)
        entries = cur.execute("SELECT t.* FROM studio.time_entries t LEFT JOIN studio.runs r ON r.id = t.run_id LEFT JOIN studio.projects p "
                              "ON p.id = r.project_id WHERE t.is_demo = %s AND (t.run_id IS NULL OR p.kind = 'simulation') AND t.started_at < %s "
                              "AND coalesce(t.ended_at, now()) > %s", [bool(runs and runs[0]["is_demo"]), b, a]).fetchall()
        spent = sum(seconds(e, a, b) for e in entries)
        return {
            "amount_krw": amount, "count": len(won), "target_krw": target, "month": a.astimezone(SEOUL).strftime("%Y-%m"),
            "rate_at_start": round(target / full) if target and full else None,
            "rate_needed": round(max(0, target - amount) / left) if target and left else None, "hours_left": left,
            "effective_hourly": round(amount / (spent / H)) if spent and won else None, "spent_hours": hours(spent),
        }

    def calendar(self, monday: date) -> dict:
        monday -= timedelta(days=monday.weekday())
        with self.s.tx() as cur:
            week = self._week(cur)
            sim_on = self.s.settings(cur)["simulation_enabled"]
            entries = [e for e in self._all(cur, "time_entries") if not e["is_demo"]]
            tasks = cur.execute(
                "SELECT t.id, t.title, t.est_hours, t.due_date, t.status, r.id AS run_id, r.project_id, p.title AS project_title FROM studio.tasks t "
                "JOIN studio.runs r ON r.id = t.run_id JOIN studio.projects p ON p.id = r.project_id WHERE NOT r.is_demo AND NOT r.paused AND r.status <> ALL(%s) "
                "AND t.status <> 'done' AND t.due_date IS NOT NULL AND t.due_date < %s AND (p.kind <> 'simulation' OR %s) ORDER BY t.due_date",
                [list(CLOSED), monday + timedelta(days=7), sim_on]).fetchall()
            due = cur.execute(
                "SELECT r.id AS run_id, r.project_id, p.title AS project_title, r.due_at FROM studio.runs r JOIN studio.projects p ON p.id = r.project_id "
                "WHERE NOT r.is_demo AND r.status <> ALL(%s) AND r.due_at >= %s AND r.due_at < %s AND (p.kind <> 'simulation' OR %s)",
                [list(CLOSED), local(monday), local(monday + timedelta(days=7)), sim_on]).fetchall()
            days = []
            for i in range(7):
                d = monday + timedelta(days=i)
                a, b = local(d), local(d + timedelta(days=1))
                days.append({**self._day(week, d), "logged": hours(sum(seconds(e, a, b) for e in entries)),
                             "tasks": [t for t in tasks if t["due_date"] == d],
                             "due": [x for x in due if a <= x["due_at"] < b]})
            now = datetime.now(UTC)
            start, end = local(monday), local(monday + timedelta(days=7))
            left = week.free_hours(max(start, now), end) if end > now else 0
            overdue = [t for t in tasks if t["due_date"] < monday]
            planned = sum(float(t["est_hours"] or 0) for t in tasks)
            return {"monday": monday, "days": days, "available": round(sum(d["hours"] for d in days), 2), "left": left, "planned": planned,
                    "unestimated": sum(t["est_hours"] is None for t in tasks), "overdue": overdue,
                    "overload": end > now and planned > left, "blocks": week.blocks}

    def analytics(self, month: str, show: str) -> dict:
        a, b = month_range(month)
        with self.s.tx() as cur:
            self.s.post_fixed(cur)
            week, settings = self._week(cur), self.s.settings(cur)
            owned = {r["id"] for r in cur.execute("SELECT id FROM studio.projects WHERE workspace_id=%s", [self.s.ws(cur)])}
            runs = [r for r in self._runs(cur, show) if r["project_id"] in owned]
            ids, m = {r["id"] for r in runs}, self.metrics(cur, runs, week)
            demo = show == "demo"
            entries = [e for e in self._all(cur, "time_entries") if e["is_demo"] == demo and (e["run_id"] in ids or (e["run_id"] is None and show in ("real", "demo")))]
            sessions = [x for x in self._all(cur, "sessions") if x["run_id"] in ids]
            sessions += [t for t in self._turns(cur) if t["run_id"] in ids or (t["run_id"] is None and show == "real")]
            costs = [c for c in self._costs(cur) if (c["run_id"] in ids or (c["run_id"] is None and show == "real"))
                     and a.date() <= c["incurred_on"] < b.date()]
            weeks, cats, x = [], defaultdict(float), a
            while x < b:
                y = min(b, local(x.astimezone(SEOUL).date() + timedelta(days=7 - x.astimezone(SEOUL).weekday())))
                weeks.append({"start": x.astimezone(SEOUL).date(), "end": (y - timedelta(days=1)).astimezone(SEOUL).date(),
                              "direct": hours(sum(seconds(e, x, y) for e in entries)),
                              "agent": hours(sum(self._agent_seconds(s, x, y) for s in sessions)),
                              "cost": sum(c["amount_krw"] or 0 for c in costs if x.date() <= c["incurred_on"] < y.date())})
                x = y
            for e in entries:
                cats[e["category"]] += seconds(e, a, b)
            cost_rows = [{"category": k, **{basis: sum(c["amount_krw"] or 0 for c in costs if c["category"] == k and c["basis"] == basis) for basis in ("actual", "estimate")},
                          "unknown": sum(c["amount_krw"] is None for c in costs if c["category"] == k)} for k in ("subscription", "metered", "infra", "other")]
            ended = [r for r in runs if r["ended_at"] and a <= r["ended_at"] < b]
            return {
                "performance": performance.projects(cur, runs, m),
                "month": month, "weeks": weeks, "categories": {k: hours(v) for k, v in cats.items() if v}, "costs": cost_rows,
                "virtual": self._virtual(cur, runs, settings, week, month) if show in ("simulation", "demo") else None,
                "runs": [{**self._brief(r), **{k: m[r["id"]][k] for k in ("direct_hours", "hourly_krw", "cost_actual", "cost_estimate", "cost_unknown", "cost_count",
                                                                           "interventions", "work_minutes")}, "retro": r["retro"]} for r in ended],
            }

    def _costs(self, cur) -> list[dict]:
        """프로젝트 비용과 이 작업 공간의 공통 비용"""
        return cur.execute("SELECT * FROM studio.costs WHERE workspace_id IS NULL OR workspace_id = %s ORDER BY id", [self.s.ws(cur)]).fetchall()

    def _ledger(self, cur, start: date, end: date) -> list[dict]:
        self.s.post_fixed(cur)
        return cur.execute("SELECT c.*, p.id AS project_id, p.title AS project_title FROM studio.costs c LEFT JOIN studio.runs r ON r.id = c.run_id "
                           "LEFT JOIN studio.projects p ON p.id = r.project_id WHERE coalesce(p.workspace_id, c.workspace_id) = %s AND c.incurred_on >= %s AND c.incurred_on < %s AND NOT coalesce(r.is_demo, false) "
                           "ORDER BY c.incurred_on DESC, c.id DESC", [self.s.ws(cur), start, end]).fetchall()

    def ledger(self, month: str) -> dict:
        """한 달의 비용 명세와 등록한 월 고정비"""
        a, b = (x.date() for x in month_range(month))
        with self.s.tx() as cur:
            year = self._ledger(cur, a.replace(month=1), a.replace(year=a.year + 1, month=1))
            return {"month": month, "entries": [c for c in year if a <= c["incurred_on"] < b], "year_total": sum(c["amount_krw"] or 0 for c in year),
                    "fixed": cur.execute("SELECT * FROM studio.fixed_costs WHERE workspace_id = %s ORDER BY end_month IS NOT NULL, pay_day, id", [self.s.ws(cur)]).fetchall(),
                    "budget_krw": self.s.settings(cur)["budget_krw"]}

    def ledger_csv(self, year: int) -> str:
        if not 2000 <= year <= 2999:
            raise StoreError("INVALID", "연도가 올바르지 않습니다.")
        with self.s.tx() as cur:
            rows = self._ledger(cur, date(year, 1, 1), date(year + 1, 1, 1))[::-1]
        kind = {"subscription": "구독", "metered": "사용량 과금", "infra": "인프라", "other": "기타"}
        receipt = {"unknown": "미확인", "tax_invoice": "세금계산서", "card": "카드 전표", "cash": "현금영수증", "foreign": "해외 영수증", "none": "없음"}
        cols = {"날짜": lambda c: c["incurred_on"], "내용": lambda c: c["note"], "거래처": lambda c: c["vendor"], "종류": lambda c: kind[c["category"]],
                "고정비": lambda c: "예" if c["fixed_id"] else "", "프로젝트": lambda c: c["project_title"] or "공통",
                "금액(원)": lambda c: "미확인" if c["amount_krw"] is None else c["amount_krw"], "그중 부가세(원)": lambda c: "미확인" if c["vat_krw"] is None else c["vat_krw"],
                "금액 근거": lambda c: "실제" if c["basis"] == "actual" else "추정", "증빙": lambda c: receipt[c["receipt"]], "증빙 위치": lambda c: c["evidence"],
                "통화": lambda c: c["currency"], "원래 금액": lambda c: "" if c["amount_original"] is None else float(c["amount_original"])}
        return to_csv([{k: f(c) for k, f in cols.items()} for c in rows], list(cols))

    def benchmark(self, ids: list[int]) -> dict:
        """첫 번째 실행을 대조군으로 둔다."""
        with self.s.tx() as cur:
            week = self._week(cur)
            pool = [r for r in self._runs(cur, "any") if not r["is_demo"] or r["id"] in ids]
            choices = [self._brief(r) for r in pool if r["started_at"]]
            if not ids:
                return {"choices": choices, "rows": []}
            if not 2 <= len(ids) <= 3 or len(set(ids)) != len(ids):
                raise StoreError("INVALID", "서로 다른 실행 2~3개를 고르세요.")
            runs = [next((r for r in pool if r["id"] == i), None) for i in ids]
            if None in runs:
                raise StoreError("NOT_FOUND", "실행이 없습니다.")
            m, base = self.metrics(cur, runs, week), runs[0]
            rows = []
            for r in runs:
                ev = cur.execute("SELECT summary FROM studio.evaluations WHERE run_id = %s ORDER BY id DESC LIMIT 1", [r["id"]]).fetchone()
                tries = cur.execute("SELECT count(*) AS n FROM studio.evaluations WHERE run_id = %s", [r["id"]]).fetchone()["n"]
                row = {**self._brief(r), "metrics": m[r["id"]], "conditions": r["conditions"], "evaluation": ev and ev["summary"], "attempts": tries,
                       "virtual_on_time": None if r["delivered_vday"] is None or r["due_vday"] is None else r["delivered_vday"] <= r["due_vday"],
                       "actual_on_time": None if not r["delivered_at"] or not r["due_at"] else r["delivered_at"] <= r["due_at"]}
                if r is not base:
                    row["saving"] = self.saving(cur, r, base, m[r["id"]], m[base["id"]])
                    row["differences"] = self._differences(base, r)
                rows.append(row)
            return {"choices": choices, "rows": rows}

    @staticmethod
    def _differences(a: dict, b: dict) -> list[str]:
        out = [f"{k}: {a['conditions'].get(k, '기록 없음')} → {b['conditions'].get(k, '기록 없음')}"
               for k in sorted({*a["conditions"], *b["conditions"]}) if a["conditions"].get(k) != b["conditions"].get(k)]
        if a["budget_krw"] != b["budget_krw"]:
            out.append("예산이 다름")
        if a["prior_exposure"] != b["prior_exposure"]:
            out.append("한쪽만 앞선 풀이를 본 상태")
        if a["persona"] != b["persona"]:
            out.append("고객 유형이 다름")
        return out

    def benchmark_csv(self, ids: list[int]) -> str:
        cols = {"실행": lambda r: f"{r['project_title']} / {r['label']}", "환경": lambda r: r["env"], "상태": lambda r: r["status"],
                "직접시간": lambda r: r["metrics"]["direct_hours"], "에이전트시간": lambda r: r["metrics"]["agent_hours"],
                "실제비용": lambda r: r["metrics"]["cost_actual"] if r["metrics"]["cost_count"] else "기록 없음",
                "추정비용": lambda r: r["metrics"]["cost_estimate"] if r["metrics"]["cost_count"] else "기록 없음",
                "미확인비용건수": lambda r: r["metrics"]["cost_unknown"], "본업중개입": lambda r: r["metrics"]["work_touches"],
                "절감시간": lambda r: "" if "saving" not in r else r["saving"]["hours"] if r["saving"]["hours"] is not None else "미산정",
                "제외사유": lambda r: r.get("saving", {}).get("reason", ""), "조건차이": lambda r: " / ".join(r.get("differences", []))}
        return to_csv([{k: f(r) for k, f in cols.items()} for r in self.benchmark(ids)["rows"]], list(cols))


def to_csv(rows: list[dict], cols: list[str]) -> str:
    """스프레드시트가 글자를 수식으로 실행하지 못하게 앞에 작은따옴표를 붙인다. 숫자는 그대로 둔다."""
    def safe(v):
        return "'" + v if isinstance(v, str) and v.lstrip()[:1] in ("=", "+", "-", "@") or isinstance(v, str) and v[:1] in ("\t", "\r") else v
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\r\n")
    w.writerow(cols)
    w.writerows([safe(jsonable(r[c])) for c in cols] for r in rows)
    return "\ufeff" + out.getvalue()
