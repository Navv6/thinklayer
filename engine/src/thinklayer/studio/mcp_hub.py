"""네 MCP의 자료 등록과 공유 설정. 조회는 각 MCP와 같은 코드를 쓴다."""
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from business_mcp.service import Business
from data_mcp.service import Data
from evaluation_mcp.service import Evaluation
from knowledge_mcp.service import Knowledge
from pydantic import Field, StrictBool

from ..store import StoreError
from .core import In, Studio

ENDINGS = {"csv": (".csv",), "json": (".json",), "sqlite": (".db", ".sqlite", ".sqlite3")}


class Source(In):
    area: Literal["knowledge", "data"]
    key: str = Field(pattern=r"^[a-z0-9][a-z0-9-]*$", max_length=60)
    name: str = Field(min_length=1, max_length=200)
    location: str = Field(min_length=1, max_length=1000)
    origin: str = Field("", max_length=1000)


class Share(In):
    evaluation: StrictBool | None = None
    business: Literal["off", "work", "money"] | None = None


def _kind(body: Source) -> tuple[str, str]:
    """(종류, 저장할 위치). 지금 읽을 수 있는 위치만 받는다."""
    if body.area == "data" and "://" in body.location:
        u = urlsplit(body.location)
        if u.scheme != "https" or not u.hostname or u.username or u.password:
            raise StoreError("INVALID", "계정 정보가 없는 https 주소만 등록할 수 있습니다.")
        return "https", body.location
    path = Path(body.location.strip('"'))
    if not path.is_absolute():
        raise StoreError("INVALID", "이 PC의 전체 경로를 입력하세요.")
    if body.area == "knowledge":
        if not path.is_dir() or path == Path(path.anchor) or path.resolve() == Path.home().resolve():
            raise StoreError("INVALID", "문서가 들어 있는 폴더를 고르세요. 드라이브나 사용자 폴더 전체는 등록할 수 없습니다.")
        return "docs", str(path.resolve())
    kind = next((k for k, ends in ENDINGS.items() if path.suffix.lower() in ends), None)
    if not kind or not path.is_file():
        raise StoreError("INVALID", "CSV, JSON, SQLite 파일(.db, .sqlite, .sqlite3)의 경로를 확인하세요.")
    return kind, str(path.resolve())


def overview(s: Studio) -> dict:
    with s.tx() as cur:
        ws = s.ws(cur)
        sources = cur.execute("SELECT id,area,key,name,kind,origin FROM public.sources WHERE workspace_id=%s "
                              "ORDER BY area,key", [ws]).fetchall()
        projects = cur.execute("SELECT id,title,kind,engine_key,share_plan,share_evaluation,share_business FROM studio.projects "
                               "WHERE workspace_id=%s AND NOT is_demo ORDER BY id DESC", [ws]).fetchall()
    return {"sources": sources, "projects": projects, "agents": _ask(Evaluation(s.url, s.workspace).agents),
            "engagements": _ask(Business(s.url, s.workspace).engagements)}


def add_source(s: Studio, body: Source) -> dict:
    kind, location = _kind(body)
    with s.tx() as cur:
        row = cur.execute("INSERT INTO public.sources (workspace_id,area,key,name,kind,location,origin) "
                          "VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id",
                          [s.ws(cur), body.area, body.key, body.name, kind, location, body.origin]).fetchone()
        if not row:
            raise StoreError("CONFLICT", "같은 키가 이미 있습니다.")
        s.audit(cur, None, "source", row["id"], "create", body.name, after={"area": body.area, "key": body.key, "kind": kind})
        return row


def remove_source(s: Studio, source_id: int) -> dict:
    """등록만 지운다. 원본 파일은 그대로 둔다."""
    with s.tx() as cur:
        row = cur.execute("DELETE FROM public.sources WHERE id=%s AND workspace_id=%s RETURNING area,key,name",
                          [source_id, s.ws(cur)]).fetchone()
        if not row:
            raise StoreError("NOT_FOUND", "등록한 자료가 아닙니다.")
        s.audit(cur, None, "source", source_id, "delete", row["name"], before=row)
        return {"ok": True}


def share(s: Studio, pid: int, body: Share) -> dict:
    with s.tx() as cur:
        old = s._project(cur, pid)
        v = {}
        if body.evaluation is not None:
            if body.evaluation and (old["kind"] != "internal" or not old["engine_key"]):
                raise StoreError("INVALID", "ThinkLayer에 연결한 일반 프로젝트만 평가를 공유할 수 있습니다.")
            v["share_evaluation"] = body.evaluation
        if body.business is not None:
            if body.business != "off" and old["kind"] == "internal":
                raise StoreError("INVALID", "외주 프로젝트만 공유할 수 있습니다.")
            v["share_business"] = body.business
        if v:
            s._update(cur, "projects", pid, v)
            s.audit(cur, None, "project", pid, "update", "MCP 공유 범위", before={k: old[k] for k in v}, after=v)
        return {"ok": True}


def _ask(fn, *args):
    try:
        return fn(*args)
    except ValueError as e:
        raise StoreError("INVALID", str(e)) from None
    except OSError:
        raise StoreError("INVALID", "자료를 읽지 못했습니다. 위치와 연결을 확인하세요.") from None


def knowledge(s: Studio, query: str) -> dict:
    return _ask(Knowledge(s.url, s.workspace).search, query)


def data(s: Studio, key: str, table: str | None) -> dict:
    d = Data(s.url, s.workspace)
    tables = _ask(d.describe, key)
    names = [t["table"] for t in tables["tables"]]
    pick = table or (names[0] if names else None)
    return {**tables, "quality": _ask(d.quality, key, pick) if pick else None}


def quality(s: Studio, pid: int) -> dict:
    with s.tx() as cur:
        key = s._project(cur, pid)["engine_key"]
    return {"quality": _ask(Evaluation(s.url, s.workspace).quality, key) if key else None}
