"""실행별 최초 계획과 산출물 대조 기록. 기존 감사 이력에 추가만 한다."""
from typing import Literal

from pydantic import Field

from ..redact import redact
from ..store import StoreError
from .core import Hours, In, Studio, Text


class Forecast(In):
    direct: float | None = Hours
    elapsed: float | None = Hours


class Review(In):
    verdict: Literal["match", "partial", "different", "missing"]
    evidence: str = Text
    artifact_id: int | None = Field(None, gt=0)


def read(cur, rid: int) -> dict | None:
    row = cur.execute(
        "SELECT created_at, after FROM studio.audit_log WHERE run_id=%s AND entity='implementation_plan' "
        "ORDER BY id LIMIT 1", [rid]).fetchone()
    if not row:
        return None
    reviews = cur.execute(
        "SELECT DISTINCT ON (entity_id) entity_id, after, created_at FROM studio.audit_log "
        "WHERE run_id=%s AND entity='output_review' ORDER BY entity_id, id DESC", [rid])
    return {**row["after"], "saved_at": row["created_at"],
            "reviews": {str(r["entity_id"]): {**r["after"], "at": r["created_at"]} for r in reviews}}


def _run(s: Studio, cur, rid: int, closed_ok=False):
    run = s.editable(cur, rid, closed_ok=closed_ok)  # 실행 잠금으로 중복 저장 방지
    if not cur.execute("SELECT 1 FROM studio.projects WHERE id=%s AND workspace_id=%s",
                       [run["project_id"], s.ws(cur)]).fetchone():
        raise StoreError("NOT_FOUND", "프로젝트가 없습니다.")
    return run


def save(s: Studio, rid: int, forecast: Forecast) -> dict:
    with s.tx() as cur:
        run = _run(s, cur, rid)
        if read(cur, rid):
            raise StoreError("CONFLICT", "이미 최초 계획을 저장했습니다.")
        tasks = cur.execute(
            "SELECT t.id, t.title, t.est_hours, r.title AS requirement, r.body, r.acceptance "
            "FROM studio.tasks t LEFT JOIN studio.requirements r ON r.id=t.requirement_id AND r.run_id=t.run_id "
            "WHERE t.run_id=%s ORDER BY t.id", [rid]).fetchall()
        if not tasks:
            raise StoreError("INVALID", "먼저 계획에 작업을 추가하세요.")
        s.audit(cur, rid, "implementation_plan", rid, "create", "최초 구현 계획 저장",
                after={**forecast.model_dump(), "goal": run["goal"], "tasks": tasks})
        return {"saved": True}


def review(s: Studio, rid: int, tid: int, body: Review) -> dict:
    with s.tx() as cur:
        _run(s, cur, rid, closed_ok=True)
        plan = read(cur, rid)
        if not plan or not any(t["id"] == tid for t in plan["tasks"]):
            raise StoreError("INVALID", "최초 계획에 없는 작업입니다.")
        if body.artifact_id and not cur.execute(
                "SELECT 1 FROM studio.artifacts WHERE run_id=%s AND id=%s", [rid, body.artifact_id]).fetchone():
            raise StoreError("INVALID", "이 실행의 산출물을 선택하세요.")
        s.audit(cur, rid, "output_review", tid, "create", "산출물 대조", after=redact(body.model_dump()))
        return {"saved": True}
