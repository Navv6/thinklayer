"""Public GitHub only. No credentials, user-supplied endpoints or redirect following."""
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import HTTPRedirectHandler, Request, build_opener

_REPO = re.compile(r"(?:https://github\.com/)?([A-Za-z0-9][A-Za-z0-9-]{0,38})/([A-Za-z0-9_.-]{1,104})/?")
_cache = {}
_lock = threading.Lock()


def repository(raw):
    match = _REPO.fullmatch((raw or "").strip())
    if not match:
        return None
    name = match[2].removesuffix(".git")
    if name in ("", ".", "..") or len(name) > 100:
        return None
    return f"{match[1]}/{name}"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _get(path):
    request = Request("https://api.github.com/repos/" + path,
                      headers={"Accept": "application/vnd.github+json", "User-Agent": "NAVV6-Project-MCP"})
    with build_opener(NoRedirect).open(request, timeout=6) as response:
        raw = response.read(2_000_001)
    if len(raw) > 2_000_000:
        raise ValueError("size")
    return json.loads(raw)


def _read(path):
    try:
        return _get(path), None
    except HTTPError as exc:
        return None, {403: "접근 제한 또는 호출 한도", 404: "공개 저장소 또는 자료 없음",
                      429: "호출 한도 초과", 409: "커밋 없음"}.get(exc.code, f"GitHub HTTP {exc.code}")
    except (OSError, ValueError):
        return None, "GitHub 연결 또는 응답 오류"


def _load(repo):
    info, error = _read(repo)
    if error or not isinstance(info, dict) or info.get("private") is not False:
        return {"status": "error", "repo": repo, "errors": {"repo": error or "공개 저장소가 아닙니다."}}
    branch = info["default_branch"]
    paths = {"commits": "/commits?per_page=5&sha=" + quote(branch, safe=""),
             "pulls": "/pulls?state=all&per_page=5&sort=updated",
             "issues": "/issues?state=open&per_page=20&sort=updated",
             "workflows": "/actions/runs?per_page=5&branch=" + quote(branch, safe="")}
    with ThreadPoolExecutor(max_workers=4) as pool:
        data = dict(zip(paths, pool.map(_read, [repo + suffix for suffix in paths.values()])))
    errors = {k: err for k, (_, err) in data.items() if err}
    base = "https://github.com/" + repo
    commits = [{"sha": c["sha"], "title": c["commit"]["message"].partition("\n")[0][:240],
                "at": c["commit"]["committer"]["date"], "url": base + "/commit/" + c["sha"]}
               for c in data["commits"][0] or []]
    def tickets(key):
        return [{"number": t["number"], "title": t["title"][:240], "at": t["updated_at"],
                 "state": "merged" if t.get("merged_at") else t["state"],
                 "url": base + ("/pull/" if key == "pulls" else "/issues/") + str(t["number"])}
                for t in data[key][0] or [] if "pull_request" not in t][:5]
    workflows = [{"name": w["name"], "sha": w["head_sha"], "state": w["conclusion"] or w["status"],
                  "url": base + "/actions/runs/" + str(w["id"])}
                 for w in (data["workflows"][0] or {}).get("workflow_runs", [])]
    return {"status": "partial" if errors else "ok", "repo": repo, "branch": branch, "url": base,
            "commits": commits, "pulls": tickets("pulls"), "issues": tickets("issues"),
            "workflows": workflows, "errors": errors}


def snapshot(repo):
    if not repo:
        return {"status": "unlinked"}
    if repository(repo) != repo:
        raise ValueError("저장소 형식을 확인하세요.")
    with _lock:
        cached = _cache.get(repo)
        if cached and cached[0] > time.monotonic():
            return cached[1]
    try:
        result = _load(repo)
    except (TypeError, KeyError, AttributeError, ValueError):
        result = {"status": "error", "repo": repo, "errors": {"repo": "GitHub 응답 형식 오류"}}
    result["fetched_at"] = datetime.now(UTC).isoformat()
    with _lock:
        if len(_cache) >= 128:
            _cache.pop(next(iter(_cache)))
        _cache[repo] = (time.monotonic() + (120 if result["status"] == "ok" else 30), result)
    return result
