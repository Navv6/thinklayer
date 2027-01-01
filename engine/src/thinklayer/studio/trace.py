"""Human attachment and reconciliation of Orca attempts. No dispatch or polling worker."""
from typing import Annotated, Literal

from pydantic import Field, TypeAdapter

from .core import In, Studio
from ..store import StoreError


class Attach(In):
    action: Literal["attach"]
    attempt: int = Field(gt=0)
    project: str = Field(min_length=1, max_length=120)
    requirement: str = Field(min_length=1, max_length=120)
    revision: int = Field(gt=0)
    seconds: int = Field(gt=0, le=604800)
    budget: int = Field(gt=0, le=10**12)


class Settle(In):
    action: Literal["apply", "close"]
    attempt: int = Field(gt=0)
    cost: int = Field(ge=0, le=10**12)


Command = TypeAdapter(Annotated[Attach | Settle, Field(discriminator="action")])


def snapshot(cur, ws, number):
    row = cur.execute("""
        SELECT r.id AS attempt,p.key AS project,r.task_ref,r.dispatch_ref,r.continues_run_id,
               r.status,r.summary,r.next_step,r.started_at,r.ended_at,
               ceil(extract(epoch FROM coalesce(r.ended_at,now())-r.started_at))::bigint AS elapsed,
               r.status='running' AND coalesce((SELECT max(created_at) FROM public.events WHERE run_id=r.id),
                   r.started_at)<now()-interval '15 minutes' AS stale
        FROM public.runs r JOIN public.projects p ON p.id=r.project_id
        WHERE r.workspace_id=%s AND r.id=%s AND r.actor_kind='agent'
        """, [ws, number]).fetchone()
    if not row or not all((row[k] or '').strip() for k in ('task_ref', 'dispatch_ref')):
        raise StoreError("NOT_FOUND", "작업 공간과 Orca 작업·배정 번호를 확인하세요.")
    row["tests"] = cur.execute("""
        SELECT id,title,outcome,data->>'artifact' AS artifact FROM public.events
        WHERE run_id=%s AND kind='verification' ORDER BY id""", [number]).fetchall()
    return row


def trace(s: Studio, rid: int, tid: int, body=None):
    cmd = Command.validate_python(body) if body is not None else None
    with s.tx() as cur:
        if cmd:
            s.editable(cur, rid)
        task = cur.execute("""
            SELECT t.status,t.depends_on,p.workspace_id AS ws,p.id AS studio_project
            FROM studio.tasks t JOIN studio.runs r ON r.id=t.run_id
            JOIN studio.projects p ON p.id=r.project_id JOIN public.workspaces w ON w.id=p.workspace_id
            WHERE t.id=%s AND r.id=%s AND w.key=%s AND w.kind='internal'
            AND p.kind='internal' AND NOT p.is_demo AND NOT r.is_demo""", [tid, rid, s.workspace]).fetchone()
        if not task:
            raise StoreError("NOT_FOUND", "현재 작업 공간의 일반 작업만 연결할 수 있습니다.")
        rows = cur.execute("""SELECT after FROM studio.audit_log
            WHERE entity='orca_attempt' AND run_id=%s AND entity_id=%s ORDER BY id""", [rid, tid]).fetchall()
        history = {}
        for row in rows:
            doc = row["after"]
            history[doc["attempt"]] = doc
        attempts = list(history.values())
        last = attempts[-1] if attempts else None
        active = last and last["action"] == "attach"
        ws = task["ws"]
        if active:
            last.update(snapshot(cur, ws, last["attempt"]))
        spent = sum(a.get("cost", 0) for a in attempts)
        elapsed = sum(a["elapsed"] for a in attempts)
        if not cmd:
            return {"attempts": attempts, "spent": spent, "elapsed": elapsed,
                    "limited": bool(last and (spent >= last["budget"] or elapsed >= last["seconds"]))}
        if task["status"] == "done":
            raise StoreError("CONFLICT", "이미 완료된 작업입니다.")
        if isinstance(cmd, Attach):
            if not last and task["status"] == "blocked":
                raise StoreError("CONFLICT", "작업의 막힘을 먼저 해소하세요.")
            if active or len(attempts) >= 3:
                raise StoreError("CONFLICT", "진행 중인 시도가 있거나 총 3회 한도에 도달했습니다.")
            info = snapshot(cur, ws, cmd.attempt)
            if info["project"] != cmd.project or info["status"] != "running":
                raise StoreError("CONFLICT", "해당 프로젝트에서 실행 중인 시도만 연결하세요.")
            if last and (info["continues_run_id"] != last["attempt"] or info["task_ref"] != last["task_ref"]
                         or any(last[k] != getattr(cmd, k) for k in ("project","requirement","revision","seconds","budget"))):
                raise StoreError("CONFLICT", "재시도는 동일 작업·버전·한도로 이전 시도를 이어야 합니다.")
            if spent >= cmd.budget or elapsed + info["elapsed"] >= cmd.seconds:
                raise StoreError("CONFLICT", "누적 한도를 소진했습니다.")
            cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", [f"orca:{ws}"])
            if cur.execute("""SELECT 1 FROM studio.audit_log WHERE entity='orca_attempt'
                AND after->>'workspace'=%s AND (after->>'dispatch_ref'=%s OR after->>'attempt'=%s
                OR (after->>'task_ref'=%s AND entity_id<>%s))""",
                [str(ws), info["dispatch_ref"], str(cmd.attempt), info["task_ref"], tid]).fetchone():
                raise StoreError("CONFLICT", "이미 연결된 Orca 작업 또는 시도입니다.")
            doc = {**info, **cmd.model_dump(), "workspace": ws, "studio_project": task["studio_project"]}
            status = "doing"
        else:
            if not active or last["attempt"] != cmd.attempt or last["status"] == "running":
                raise StoreError("CONFLICT", "연결한 시도를 먼저 종료하세요.")
            doc = {**last, **cmd.model_dump()}
            status = "blocked"
            if cmd.action == "apply":
                test = doc["tests"][-1] if doc["tests"] else {}
                if (doc["status"] != "succeeded" or test.get("outcome") != "passed"
                        or cur.execute("SELECT 1 FROM public.failures WHERE run_id=%s AND state<>'resolved'",
                                       [cmd.attempt]).fetchone()
                        or not (test.get("artifact") or "").strip() or not doc["summary"].strip()):
                    raise StoreError("INCOMPLETE", "성공한 실행과 마지막 통과 시험의 산출물 참조가 필요합니다.")
                if elapsed > doc["seconds"] or spent + cmd.cost > doc["budget"]:
                    raise StoreError("CONFLICT", "한도 초과로 완료 반영할 수 없습니다.")
                if task["depends_on"] and not cur.execute(
                    "SELECT 1 FROM studio.tasks WHERE id=%s AND run_id=%s AND status='done'",
                    [task["depends_on"], rid]).fetchone():
                    raise StoreError("INCOMPLETE", "선행 작업을 먼저 완료하세요.")
                status = "done"
        if cmd.action != "close":
            item = cur.execute("""SELECT i.id FROM public.items i JOIN public.projects p ON p.id=i.project_id
                JOIN public.approvals a ON a.item_id=i.id AND a.revision=i.confirmed_revision
                JOIN public.item_revisions v ON v.item_id=i.id AND v.revision=a.revision
                WHERE i.workspace_id=%s AND p.key=%s AND i.key=%s AND i.kind='requirement'
                AND a.revision=%s AND a.decision='approved' AND v.action='set' FOR SHARE OF i""",
                [ws,doc["project"],doc["requirement"],doc["revision"]]).fetchone()
            if not item or (last and last["item_id"] != item["id"]):
                raise StoreError("CONFLICT", "현재 승인된 요구사항 버전이 아닙니다.")
            doc["item_id"] = item["id"]
        cur.execute("UPDATE studio.tasks SET status=%s,blocked_reason=%s WHERE id=%s",
                    [status, "Orca 시도 종료 · 검토 필요" if status == "blocked" else "", tid])
        s.audit(cur, rid, "orca_attempt", tid, cmd.action, f"Orca #{cmd.attempt} · {status}", after=doc)
        return {"status": status}
