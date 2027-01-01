"""PC에서 프로젝트 연결을 구성한다. 실제 조회는 Project MCP와 같은 읽기 서비스를 쓴다."""
from project_mcp.github import repository
from project_mcp.service import Projects
from pydantic import StrictBool

from ..store import StoreError
from .core import In, Studio


class Settings(In):
    project: str
    repo: str | None
    share_plan: StrictBool


def _linked(s, cur, pid):
    row = cur.execute("""
        SELECT p.engine_key,p.share_plan,e.id AS engine_id,e.repo_url
        FROM studio.projects p JOIN public.projects e ON e.workspace_id=p.workspace_id AND e.key=p.engine_key
        WHERE p.id=%s AND p.workspace_id=%s AND NOT p.is_demo AND p.kind='internal'
    """, [pid, s.ws(cur)]).fetchone()
    if not row:
        raise StoreError("NOT_FOUND", "이 작업 공간의 ThinkLayer 프로젝트를 먼저 연결하세요.")
    return row


def configure(s: Studio, pid: int, settings: Settings):
    repo = repository(settings.repo)
    if settings.repo and not repo:
        raise StoreError("INVALID", "공개 GitHub 저장소를 소유자/저장소 형식으로 입력하세요.")
    with s.tx() as cur:
        s._project(cur, pid)
        row = _linked(s, cur, pid)
        if settings.project != row["engine_key"]:
            raise StoreError("CONFLICT", "연결 프로젝트가 바뀌었습니다. 새로고침하세요.")
        url = f"https://github.com/{repo}" if repo else None
        cur.execute("UPDATE public.projects SET repo_url=%s WHERE id=%s", [url, row["engine_id"]])
        cur.execute("UPDATE studio.projects SET share_plan=%s WHERE id=%s", [settings.share_plan, pid])
        s.audit(cur, None, "project", pid, "update", "Project MCP 연결",
                before={"repo": repository(row["repo_url"]), "share_plan": row["share_plan"]},
                after={"repo": repo, "share_plan": settings.share_plan})
    return {"ok": True}


def report(s: Studio, pid: int, rid: int, day: str | None):
    with s.tx() as cur:
        row = _linked(s, cur, pid)
        if not cur.execute("SELECT 1 FROM studio.runs WHERE id=%s AND project_id=%s AND NOT is_demo",
                           [rid, pid]).fetchone():
            raise StoreError("NOT_FOUND", "이 프로젝트의 실행이 아닙니다.")
    try:
        return Projects(s.url, s.workspace).report(row["engine_key"], rid if row["share_plan"] else None, day)
    except (ValueError, OverflowError) as e:
        raise StoreError("INVALID", "날짜 또는 공유 실행을 확인하세요.") from e
