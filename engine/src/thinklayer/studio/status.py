"""DB, MCP 서버, 로그 수집, 등록 자료의 지금 상태. 경로와 오류 원문은 화면에 보내지 않는다."""
import asyncio
import os
import shutil
import threading
import time
from datetime import UTC, datetime, timedelta
from importlib.metadata import version
from pathlib import Path

import business_mcp
import data_mcp
import evaluation_mcp
import knowledge_mcp
import project_mcp
import psycopg
from psycopg import sql

from .. import db
from ..store import StoreError
from .collect import EVERY_SECONDS, FIRST_DAYS, Collector
from .core import Studio

# 이름: (명령, 함께 만든 버전, 점검할 때 부르는 도구)
SERVERS = {
    "thinklayer": (["thinklayer", "mcp"], version("thinklayer"), "list_projects"),
    "project": (["project-mcp"], project_mcp.__version__, "list_projects"),
    "knowledge": (["knowledge-mcp"], knowledge_mcp.__version__, "list_sources"),
    "evaluation": (["evaluation-mcp"], evaluation_mcp.__version__, "agent_performance"),
    "data": (["data-mcp"], data_mcp.__version__, "list_data"),
    "business": (["business-mcp"], business_mcp.__version__, "list_engagements"),
}
PROBE_SECONDS = 30
STALE = timedelta(seconds=EVERY_SECONDS * 6)
_probed: dict[str, dict] = {}
_probing = threading.Lock()


def find(name: str) -> str | None:
    """바탕화면 실행기는 PATH가 짧을 수 있어 uv의 기본 설치 폴더도 본다."""
    return shutil.which(name) or shutil.which(name, path=str(Path.home() / ".local" / "bin"))


def _database(s: Studio) -> dict:
    try:
        began = time.perf_counter()
        with s.tx() as cur:
            row = cur.execute("SELECT split_part(current_setting('server_version'), ' ', 1) AS version, pg_database_size(current_database()) AS bytes").fetchone()
            ms = round((time.perf_counter() - began) * 1000)
            backup = cur.execute("SELECT max(created_at) AS at FROM studio.audit_log WHERE action='backup'").fetchone()["at"]
        return {"ok": True, "ms": ms, **row, "backup_at": backup, **db.state(s.url)}
    except psycopg.OperationalError:
        return {"ok": False}


def _sources(s: Studio) -> list[dict]:
    with s.tx() as cur:
        rows = cur.execute("SELECT id,area,key,name,kind,location FROM public.sources WHERE workspace_id=%s ORDER BY area,key",
                           [s.ws(cur)]).fetchall()
    for r in rows:
        path = Path(r.pop("location"))
        r["ok"] = None if r["kind"] == "https" else path.is_dir() if r["kind"] == "docs" else path.is_file()
    return rows


def _problems(d: dict) -> list[dict]:
    out = []

    def add(area, text, fix):
        out.append({"area": area, "text": text, "fix": fix})
    base, logs = d["database"], d["collector"]
    if not base["ok"]:
        add("database", "DB에 연결하지 못했습니다.", "Docker Desktop이 켜져 있는지 확인하세요.")
        return out
    if base["missing"]:
        add("database", f"적용하지 않은 DB 업데이트 {len(base['missing'])}개", "백업한 뒤 thinklayer db migrate를 실행하세요.")
    if base["changed"]:
        add("database", "이미 적용한 DB 업데이트 파일이 바뀌었습니다.", "설치한 버전이 맞는지 확인하세요.")
    if base["newer"]:
        add("database", "DB가 이 Studio보다 새 버전입니다.", "Studio를 새 버전으로 다시 설치하세요.")
    if logs["state"] == "failed":
        add("collector", f"로그 수집이 실패하고 있습니다 ({logs['error']['type']}).", "30초마다 다시 시도합니다. 계속되면 Studio를 다시 켜세요.")
    elif logs["state"] == "stopped":
        add("collector", "로그 수집이 멈췄습니다.", "Studio를 다시 켜세요.")
    for x in d["sources"]:
        if x["ok"] is False:
            add("sources", f"'{x['name']}' 자료를 찾을 수 없습니다.", "위치를 되돌리거나 MCP 화면에서 해제하고 다시 등록하세요.")
    for x in d["servers"]:
        p, name = x["probe"], "ThinkLayer" if x["name"] == "thinklayer" else x["name"].title()
        if not x["installed"]:
            continue  # 쓰지 않는 서버는 설치하지 않아도 된다
        if p and not p["ok"]:
            add("servers", f"{name} MCP가 점검에 응답하지 않았습니다.", p["reason"])
        elif p and p["version"] != x["expected"]:
            add("servers", f"{name} MCP가 이 Studio와 다른 버전입니다.", "저장소의 최신 코드로 다시 설치하세요.")
    return out


def _collector(c: Collector) -> dict:
    at, failed = c.seen.get("at"), c.error
    alive = bool(c.thread and c.thread.is_alive())
    state = ("stopped" if not alive else "failed" if failed and (not at or failed["at"] > at)
             else "starting" if not at else "stopped" if datetime.now(UTC) - at > STALE else "ok")
    return {"state": state, "at": at, "error": failed, "every_seconds": EVERY_SECONDS, "days": FIRST_DAYS,
            "agents": c.seen.get("agents", [])}


def overview(s: Studio, c: Collector) -> dict:
    base = _database(s)
    uses = c.seen.get("uses", {})
    doc = {"checked_at": datetime.now(UTC), "database": base, "collector": _collector(c),
           "sources": _sources(s) if base["ok"] and not base["missing"] else [],
           "servers": [{"name": n, "command": " ".join(cmd), "expected": want, "installed": bool(find(cmd[0])),
                        "last_use": [{"agent": a, "at": at} for a, at in sorted(uses.get(n, {}).items())],
                        "probe": _probed.get(n)} for n, (cmd, want, _) in SERVERS.items()]}
    return {**doc, "problems": _problems(doc)}


async def _probe(name: str, url: str, workspace: str) -> dict:
    from mcp import Client, Implementation, StdioServerParameters, stdio_client
    (cmd, *args), _, tool = SERVERS[name]
    exe = find(cmd)
    if not exe:
        return {"ok": False, "reason": "설치되지 않았습니다."}
    env = {k: v for k, v in os.environ.items() if k not in ("THINKLAYER_DATABASE_URL", "THINKLAYER_STUDIO_KEY", "THINKLAYER_ACTOR")}
    params = StdioServerParameters(command=exe, args=args, env={**env, "THINKLAYER_AGENT_URL": url, "THINKLAYER_WORKSPACE": workspace})
    began = time.perf_counter()
    try:
        with open(os.devnull, "w") as quiet:  # 바탕화면 실행기에는 표준 오류가 없다
            async with asyncio.timeout(PROBE_SECONDS):
                async with Client(stdio_client(params, errlog=quiet), client_info=Implementation(name="studio-check", version="1")) as client:
                    tools = len((await client.list_tools()).tools)
                    bad = (await client.call_tool(tool, {})).is_error
                    found = client.server_info.version
    except TimeoutError:
        return {"ok": False, "reason": f"{PROBE_SECONDS}초 안에 응답하지 않았습니다."}
    except Exception:  # 서버가 바로 끝나면 라이브러리가 여러 종류의 오류를 묶어 던진다
        return {"ok": False, "reason": "시작하지 못했습니다. 다시 설치하고 DB 업데이트를 확인하세요."}
    if bad:
        return {"ok": False, "reason": "시작했지만 조회하지 못했습니다. DB 업데이트를 확인하세요."}
    return {"ok": True, "version": found, "tools": tools, "ms": round((time.perf_counter() - began) * 1000)}


def probe(s: Studio) -> dict:
    """서버를 실제로 켜서 조회 도구를 한 번 부른다. 10분 뒤 만료되는 임시 에이전트 계정을 쓰고 지운다."""
    if not _probing.acquire(blocking=False):
        raise StoreError("CONFLICT", "이미 점검하고 있습니다.")
    role = f"thinklayer_check_{os.urandom(4).hex()}"
    try:
        url = db.create_agent_login(s.url, role)
        with psycopg.connect(s.url, autocommit=True) as conn:
            conn.execute(sql.SQL("ALTER ROLE {} VALID UNTIL {}").format(
                sql.Identifier(role), sql.Literal((datetime.now(UTC) + timedelta(minutes=10)).isoformat())))

        async def everything():
            return await asyncio.gather(*(_probe(n, url, s.workspace) for n in SERVERS))
        now = datetime.now(UTC)
        _probed.update({n: {**r, "at": now} for n, r in zip(SERVERS, asyncio.run(everything()))})
        return {"ok": all(_probed[n]["ok"] for n in SERVERS)}
    finally:
        try:
            with psycopg.connect(s.url, autocommit=True) as conn:
                conn.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(role)))
        finally:
            _probing.release()
