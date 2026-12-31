"""조회와 계산. 값이 없으면 0으로 채우지 않고 None과 이유를 돌려준다."""

import csv
import io
from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from ..store import StoreError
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
                    "inbox_count": len(self.s.inbox()), "has_demo": bool(cur.execute("SELECT 1 FROM studio.projects WHERE is_demo LIMIT 1").fetchone())}

    def _runs(self, cur, show: str = "real") -> list[dict]:
        where = {"real": "NOT r.is_demo", "internal": "NOT r.is_demo AND p.kind = 'internal'",
                 "simulation": "NOT r.is_demo AND p.kind = 'simulation'", "demo": "r.is_demo", "any": "true"}.get(show)
        if not where:
            raise StoreError("INVALID", "필터가 올바르지 않습니다.")
        return cur.execute(f"SELECT r.*, p.title AS project_title, p.goal, p.kind FROM studio.runs r JOIN studio.projects p "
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
            if not runs:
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
                        "일시정지 중입니다." if run["paused"] else "끝난 실행입니다." if run["status"] in CLOSED else "")
            return {
                "run": run, "runs": [self._brief(r) for r in runs], "peers": peers, "metrics": m[rid], "readonly": readonly,
                "next": [] if readonly and run["status"] != "accepted" else NEXT.get(run["kind"], {}).get(run["status"], ()),
                "gates": self.s.gates(cur, run) if run["status"] in ("verify", "deliver") else [],
                "saving": self.saving(cur, run, base, m[rid], base and m[base["id"]]),
                "event_no": self.s.event_no(cur, rid), "waiting_reply": bool(cur.execute(
                    "SELECT 1 FROM studio.sim_events WHERE run_id = %s AND fired_at IS NULL AND key LIKE '%%reply:%%'", [rid]).fetchone()),
                "messages": rows("messages"), "requirements": rows("requirements"), "baselines": rows("baselines", order="version DESC"),
                "changes": rows("changes"), "tasks": rows("tasks"), "sessions": rows("sessions", order="started_at DESC"),
                "interventions": [{**i, "work": week.is_work(i["happened_at"])} for i in rows("interventions", order="happened_at DESC")],
                "decisions": rows("decisions", order="id DESC"), "costs": rows("costs", order="incurred_on DESC, id DESC"),
                "tests": [{**t, "results": results[t["id"]]} for t in tests],
                "artifacts": rows("artifacts", "id, version, name, kind, sha256, note, created_at, length(content) AS size, "
                                  "CASE WHEN kind = 'reference' THEN content END AS reference", "version DESC"),
                "evaluations": rows("evaluations", order="id DESC"), "reviews": rows("reviews", order="id DESC"),
                "times": rows("time_entries", order="started_at DESC"),
                "holds": [h["kind"] for h in rows("holds") if h["ended_at"] is None],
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
            week, settings = self._week(cur), self.s.settings(cur)
            runs = self._runs(cur, show)
            ids = {r["id"] for r in runs}
            m = self.metrics(cur, runs, week)
            demo = show == "demo"
            entries = [e for e in self._all(cur, "time_entries") if e["is_demo"] == demo and (e["run_id"] in ids or (e["run_id"] is None and show in ("real", "demo")))]
            sessions = [x for x in self._all(cur, "sessions") if x["run_id"] in ids]
            costs = [c for c in self._all(cur, "costs") if c["run_id"] in ids or (c["run_id"] is None and show == "real")]
            days = []
            for i in range((today - start_day).days + 1):
                d = start_day + timedelta(days=i)
                a, b = local(d), local(d + timedelta(days=1))
                days.append({"date": d, "direct": hours(sum(seconds(e, a, b) for e in entries)),
                             "agent": hours(sum(self._agent_seconds(x, a, b) for x in sessions)),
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
                                "JOIN studio.projects p ON p.id = r.project_id WHERE t.run_id = ANY(%s) AND t.status <> 'done' AND r.status <> ALL(%s) "
                                "ORDER BY t.due_date NULLS LAST, t.id", [list(ids), list(CLOSED)]).fetchall()
            fails = cur.execute(
                "SELECT x.id, x.actual, x.created_at, t.title, t.run_id, r.project_id, p.title AS project_title FROM studio.test_results x "
                "JOIN studio.tests t ON t.id = x.test_id JOIN studio.runs r ON r.id = t.run_id JOIN studio.projects p ON p.id = r.project_id "
                "WHERE x.result = 'fail' AND NOT EXISTS (SELECT 1 FROM studio.test_results n WHERE n.test_id = x.test_id AND n.id > x.id) AND t.run_id = ANY(%s) AND x.created_at >= %s ORDER BY x.id DESC LIMIT 5", [list(ids), since]).fetchall()
            recent = cur.execute(
                "SELECT l.*, r.project_id, p.title AS project_title FROM studio.audit_log l JOIN studio.runs r ON r.id = l.run_id "
                "JOIN studio.projects p ON p.id = r.project_id WHERE l.run_id = ANY(%s) ORDER BY l.id DESC LIMIT 8", [list(ids)]).fetchall()
            inbox = [x for x in self.s.inbox(demo) if (x["type"] == "proposal" and show == "real") or (x["type"] != "proposal" and (
                x["run_id"] if x["type"] == "change" else x["id"]) in ids)]
            nights = [{**x, "project_id": by_id[x["run_id"]]["project_id"], "project_title": by_id[x["run_id"]]["project_title"]} for x in sessions
                      if x["ended_at"] > local(today) - timedelta(hours=2) and x["started_at"] < local(today, 9 * 60)]
            return {
                "days": days, "direct_hours": round(sum(d["direct"] for d in days), 2), "agent_hours": round(sum(d["agent"] for d in days), 2),
                "saved_hours": round(sum(savings), 2) if savings else None, "saved_count": len(savings),
                "available_hours": week.free_hours(since, now), "available_set": any(b["kind"] == "available" for b in week.blocks),
                "available_left": week.free_hours(now, local(today - timedelta(days=today.weekday()) + timedelta(days=7))),
                "cost_actual": sum(c["amount_krw"] or 0 for c in in_period if c["basis"] == "actual"),
                "cost_estimate": sum(c["amount_krw"] or 0 for c in in_period if c["basis"] == "estimate"),
                "cost_unknown": sum(c["amount_krw"] is None for c in in_period), "cost_count": len(in_period),
                "budget_krw": settings["budget_krw"], "virtual": self._virtual(cur, runs, settings, week) if show in ("simulation", "demo") else None,
                "projects": [{**self._brief(r), **{k: m[r["id"]][k] for k in ("direct_hours", "risks", "blocked", "checks_passed", "checks_total")}} for r in active],
                "inbox": inbox, "today": self._day(week, today), "tasks": tasks[:6], "blocked": [t for t in tasks if t["status"] == "blocked"],
                "failures": fails, "recent": recent, "nights": nights,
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
            week, settings = self._week(cur), self.s.settings(cur)
            runs = self._runs(cur, show)
            ids, m = {r["id"] for r in runs}, self.metrics(cur, runs, week)
            demo = show == "demo"
            entries = [e for e in self._all(cur, "time_entries") if e["is_demo"] == demo and (e["run_id"] in ids or (e["run_id"] is None and show in ("real", "demo")))]
            sessions = [x for x in self._all(cur, "sessions") if x["run_id"] in ids]
            costs = [c for c in self._all(cur, "costs") if (c["run_id"] in ids or (c["run_id"] is None and show == "real"))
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
                "month": month, "weeks": weeks, "categories": {k: hours(v) for k, v in cats.items() if v}, "costs": cost_rows,
                "virtual": self._virtual(cur, runs, settings, week, month) if show in ("simulation", "demo") else None,
                "runs": [{**self._brief(r), **{k: m[r["id"]][k] for k in ("direct_hours", "hourly_krw", "cost_actual", "cost_estimate", "cost_unknown", "cost_count",
                                                                           "interventions", "work_minutes")}, "retro": r["retro"]} for r in ended],
            }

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
