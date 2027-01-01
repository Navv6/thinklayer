"""Manual, run-specific writing aids. No project transitions or outbound delivery."""
from typing import Annotated, Literal

from psycopg.errors import UndefinedColumn
from psycopg.types.json import Jsonb
from pydantic import Field, TypeAdapter

from ..redact import redact
from ..store import StoreError
from .core import In, Studio

PHASES = {"bid": "수주 전 제안", "delivery": "수주 후 계약 범위 확인 및 실행 계획"}
Section = Annotated[str, Field(min_length=1, max_length=4000, pattern=r"^[^\x00]+$")]


class Analysis(In):
    evidence: list[Section] = Field(min_length=1, max_length=15)
    requirements: Section
    approach: Section
    scope: Section
    deliverables: Section
    questions: Section
    assumptions: Section
    estimate: Section
    plan: Section


class Version(In):
    version: int = Field(strict=True, ge=0)


class Source(Version):
    action: Literal["source"]
    source: str = Field(min_length=1, max_length=20000, pattern=r"^[^\x00]+$")


    origin: str = Field(default="", max_length=500, pattern=r"^[^\x00\r\n]*$")
    allow_import: bool = Field(False, strict=True)


class Submission(In):
    project_id: int = Field(gt=0, le=2**63-1, strict=True)
    run_id: int = Field(gt=0, le=2**63-1, strict=True)
    phase: Literal["bid", "delivery"]
    expected_version: int = Field(gt=0, lt=2**63-1, strict=True)
    source: str = Field(min_length=1, max_length=20000)
    origin: str = Field(min_length=1, max_length=500)
    analysis: Analysis
    draft: str = Field(min_length=1, max_length=45000)


class Edit(Version):
    action: Literal["edit"]
    draft: str = Field(min_length=1, max_length=45000, pattern=r"^[^\x00]+$")


COMMAND = TypeAdapter(Annotated[Source | Edit, Field(discriminator="action")])


def load(s, cur, rid, phase, write=False):
    if phase not in PHASES:
        raise StoreError("INVALID", "초안 종류를 확인하세요.")
    run = s.editable(cur, rid) if write else s.run(cur, rid, lock=False)
    if run["kind"] != "internal" or run["is_demo"]:
        raise StoreError("FORBIDDEN", "일반 프로젝트에서만 외주 초안을 다룹니다.")
    key = f"{rid}:{phase}"
    try:
        row = cur.execute(
            "SELECT p.proposal_drafts -> %s::text AS doc FROM studio.projects p "
            "JOIN public.workspaces w ON w.id=p.workspace_id WHERE p.id=%s AND w.key=%s AND NOT p.is_demo",
            [key, run["project_id"], s.workspace]).fetchone()
    except UndefinedColumn:
        raise StoreError("CONFIG", "외주 초안 저장소가 준비되지 않았습니다. 0003 마이그레이션을 확인하세요.") from None
    if not row:
        raise StoreError("NOT_FOUND", "현재 작업 공간의 프로젝트가 아닙니다.")
    return run["project_id"], key, row["doc"] or {"version": 0}


def read(s: Studio, rid: int, phase: str):
    with s.tx() as cur:
        return load(s, cur, rid, phase)[2]


def change(s: Studio, rid: int, phase: str, body: dict):
    command = COMMAND.validate_python(body)

    def current(cur):
        pid, key, doc = load(s, cur, rid, phase, write=True)
        if doc["version"] != command.version:
            raise StoreError("CONFLICT", "다른 창에서 변경했습니다. 편집 내용을 복사한 뒤 새로고침하세요.")
        return pid, key, doc

    with s.tx() as cur:
        pid, key, doc = current(cur)
        if isinstance(command, Source):
            if doc.get("draft") or doc.get("analysis"):
                raise StoreError("CONFLICT", "초안이 있습니다. 새 실행을 사용하세요.")
            if command.allow_import and not command.origin:
                raise StoreError("INVALID", "등록 허용에는 출처가 필요합니다.")
            doc = redact(command.model_dump(exclude={"version", "action"}))
        else:
            if not doc.get("analysis"):
                raise StoreError("INVALID", "초안 등록 후 초안을 수정하세요.")
            doc.update(draft=redact(command.draft), edited=True)
        doc["version"] = command.version + 1
        cur.execute("UPDATE studio.projects SET proposal_drafts = proposal_drafts || %s WHERE id=%s",
                    [Jsonb({key: doc}), pid])
        label = {"source": "원문 저장", "edit": "문안 수정"}[command.action]
        s.audit(cur, rid, "proposal_draft", rid, "update", f"{PHASES[phase]} · {label}")
        return doc
