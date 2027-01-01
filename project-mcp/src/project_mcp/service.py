"""Shared query implementation for the independent stdio server and Studio."""
import hashlib
import json
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import psycopg
from psycopg.rows import dict_row

from .github import repository, snapshot

SEOUL = ZoneInfo("Asia/Seoul")


def fingerprint(value):
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False, default=str, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def comparable(report):
    data = {k: v for k, v in report.items() if k != "fingerprint"}
    if isinstance(data.get("github"), dict):
        data["github"] = {k: v for k, v in data["github"].items() if k != "fetched_at"}
    return data


def compare(left, right):
    a, b = comparable(left), comparable(right)
    for doc in (a, b):
        if not all(k in doc for k in ("project", "roadmap", "confirmed", "daily", "github")):
            raise ValueError("get_project 결과 두 개가 필요합니다.")
    changed = sorted(k for k in a.keys() | b.keys() if k not in a or k not in b or a[k] != b[k])
    complete = all(d["github"].get("status") == "ok" for d in (a, b))
    return {"same": not changed, "github_complete": complete, "changed": changed,
            "left": fingerprint(a), "right": fingerprint(b)}


def progress(roadmap, today):
    if roadmap is None:
        return None
    tasks = roadmap["tasks"]
    done = {t["id"] for t in tasks if t["status"] == "done"}
    for t in tasks:
        t["waiting"] = bool(t["depends_on"] and t["depends_on"] not in done and t["status"] != "done")
        t["overdue"] = bool(t["due_date"] and t["due_date"] < today.isoformat() and t["status"] != "done")
    available = [t["id"] for t in tasks if not t["waiting"] and t["status"] in ("todo", "doing")]
    active = roadmap["status"] in ("plan", "develop", "verify") and not roadmap["paused"]
    return {**roadmap, "total": len(tasks), "done": len(done),
            "blocked": sum(t["status"] == "blocked" for t in tasks),
            "next": available[:5] if active else []}


@dataclass(frozen=True)
class Projects:
    url: str
    workspace: str

    @contextmanager
    def read(self):
        with psycopg.connect(self.url, row_factory=dict_row, connect_timeout=5) as conn, conn.cursor() as cur:
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            cur.execute("SET LOCAL statement_timeout = '5s'")
            cur.execute("SELECT set_config('thinklayer.workspace', %s, true)", [self.workspace])
            yield cur

    def check_agent(self):
        with self.read() as cur:
            row = cur.execute("""
                SELECT NOT rolsuper AND NOT rolbypassrls
                  AND pg_has_role(current_user,'thinklayer_agent','MEMBER')
                  AND NOT has_table_privilege('public.approvals','INSERT')
                  AND NOT has_table_privilege('public.projects','UPDATE') AS ok
                FROM pg_roles WHERE rolname=current_user
            """).fetchone()
            if not row or not row["ok"]:
                raise ValueError("Project MCP에는 ThinkLayer 에이전트 계정이 필요합니다.")

    def list_projects(self):
        with self.read() as cur:
            rows = cur.execute("SELECT key,name,kind,repo_url FROM public.projects "
                               "WHERE workspace_id=public.current_workspace_id() ORDER BY key").fetchall()
            return [
                {"key": r["key"], "name": r["name"], "kind": r["kind"], "repo": repository(r["repo_url"])}
                for r in rows]

    @staticmethod
    def _project(cur, key):
        row = cur.execute("SELECT id,key,name,kind,repo_url FROM public.projects "
                          "WHERE workspace_id=public.current_workspace_id() AND key=%s", [key]).fetchone()
        if not row:
            raise ValueError("현재 작업 공간에 해당 프로젝트가 없습니다.")
        row["repo"] = repository(row.pop("repo_url"))
        return row

    def github(self, project):
        with self.read() as cur:
            repo = self._project(cur, project)["repo"]
        return snapshot(repo)

    def report(self, project, run_id=None, report_date=None, include_github=True):
        today = datetime.now(SEOUL).date()
        day = date.fromisoformat(report_date) if report_date else today
        start = datetime.combine(day, time.min, SEOUL)
        end = start + timedelta(days=1)
        with self.read() as cur:
            row = self._project(cur, project)
            pid = row.pop("id")
            roadmap = cur.execute("SELECT public.project_roadmap(%s,%s) AS doc", [project, run_id]).fetchone()["doc"]
            if run_id is not None and roadmap is None:
                raise ValueError("이 프로젝트에서 공유한 실행이 아닙니다.")
            confirmed = cur.execute("""
                SELECT i.key,i.kind,v.title,v.revision FROM public.items i JOIN public.item_revisions v
                ON v.item_id=i.id AND v.revision=i.confirmed_revision
                WHERE i.project_id=%s AND i.kind IN ('requirement','decision') AND v.action='set'
                ORDER BY i.kind,i.key
            """, [pid]).fetchall()
            runs = cur.execute("""
                SELECT id,actor,status,goal,summary,next_step,started_at,ended_at FROM public.runs
                WHERE project_id=%s AND started_at<%s AND (ended_at IS NULL OR ended_at>=%s)
                ORDER BY id DESC LIMIT 51
            """, [pid, end, start]).fetchall()
            events = cur.execute("""
                SELECT kind,outcome,count(*) AS n FROM public.events
                WHERE project_id=%s AND created_at>=%s AND created_at<%s
                GROUP BY kind,outcome ORDER BY kind,outcome
            """, [pid, start, end]).fetchall()
            failures = cur.execute("SELECT id,title,state FROM public.failures WHERE project_id=%s "
                                   "AND state<>'resolved' ORDER BY id DESC LIMIT 20", [pid]).fetchall()
        report = {"project": row, "roadmap": progress(roadmap, today), "confirmed": confirmed,
                  "open_failures": failures,
                  "daily": {"date": day.isoformat(), "timezone": "Asia/Seoul", "runs": runs[:50],
                            "more_runs": len(runs) > 50, "events": events},
                  "github": snapshot(row["repo"]) if include_github else {"status": "skipped"}}
        report = json.loads(json.dumps(report, default=str, ensure_ascii=False))
        report["fingerprint"] = fingerprint(comparable(report))
        return report
