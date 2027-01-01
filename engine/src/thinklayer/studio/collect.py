"""이 컴퓨터의 에이전트 세션 기록에서 실행 시간과 결과를, ui_change 기록에서 화면 파일을 가져온다.

대화 내용은 읽어도 저장하지 않는다. 이 작업 공간의 ThinkLayer 실행과 이어진 폴더의 세션만 가져온다.
"""

import hashlib
import json
import os
import re
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from .core import Studio
from . import ai_review

EVERY_SECONDS = 30
FIRST_DAYS = 30                       # 처음 켤 때 거슬러 읽는 기간
IDLE = timedelta(minutes=30)          # 이보다 오래 기록이 없으면 일한 시간으로 세지 않는다
LOST = timedelta(days=1)              # 이때까지 화면 파일이 없으면 포기한다
MAX_IMAGE = 5_000_000
MAGIC = ((b"\x89PNG\r\n\x1a\n", "image/png"), (b"\xff\xd8\xff", "image/jpeg"))


@dataclass
class Turn:
    started_at: datetime
    ended_at: datetime
    result: str = ""                  # 비어 있으면 아직 끝나지 않았다
    model: str = ""
    runs: list[tuple[int, datetime]] = field(default_factory=list)  # (실행 번호, 시작 시각)


@dataclass
class Log:
    """세션 기록 파일 하나를 어디까지 읽었는지와 그 안의 구간."""
    agent: str
    path: Path
    offset: int = 0
    session_id: str = ""
    cwd: str = ""                     # 대화를 시작한 폴더. 도중에 옮겨도 같은 작업이다
    model: str = ""
    skip: bool = False                # 하위 에이전트. 부모의 시간에 이미 들어 있다
    turns: list[Turn] = field(default_factory=list)
    calls: dict[str, bool] = field(default_factory=dict)
    last_message: str = ""
    saved: dict[datetime, tuple] = field(default_factory=dict)
    uses: dict[str, datetime] = field(default_factory=dict)  # MCP 서버별 마지막 호출. 내용은 남기지 않는다

    def touch(self, at: datetime, start: bool) -> None:
        """활동 시각을 반영한다. start가 참일 때만 새 구간을 연다."""
        t = self.turns[-1] if self.turns else None
        if t and not t.result and at - t.ended_at > IDLE:
            t.result, t = "interrupted", None
            start = True
        if t and not t.result:
            t.ended_at = max(t.ended_at, at)
        elif start:
            self.turns.append(Turn(at, at))

    def used(self, server: Any, at: datetime) -> None:
        """등록한 이름이 project든 project-mcp든 같은 서버로 본다."""
        name = str(server or "").lower().removesuffix("-mcp").removesuffix("_mcp")
        self.uses[name] = max(self.uses.get(name, at), at)

    def finish(self, at: datetime, result: str) -> None:
        self.touch(at, False)
        if self.turns and not self.turns[-1].result:
            self.turns[-1].result = result
            self.turns[-1].model = self.model

    def started(self, result: Any) -> None:
        """start_run이 돌려준 번호와 시각. 둘 다 DB와 맞아야 이 작업 공간의 실행으로 본다."""
        doc = unwrap(result)
        if self.turns and isinstance(doc.get("id"), int) and (at := when(doc.get("started_at"))):
            self.turns[-1].runs.append((doc["id"], at))


def when(value: Any) -> datetime | None:
    try:
        at = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return at if at.tzinfo else None
    except ValueError:
        return None


def unwrap(value: Any, depth: int = 0) -> dict:
    """MCP 결과는 에이전트마다 다른 깊이로 감싸여 있다."""
    if depth > 6:
        return {}
    if isinstance(value, str):
        try:
            return unwrap(json.loads(value), depth + 1)
        except ValueError:
            return {}
    if isinstance(value, list):
        return unwrap(value[0], depth + 1) if value else {}
    if not isinstance(value, dict):
        return {}
    if "id" in value:
        return value
    return unwrap(next((value[k] for k in ("result", "structuredContent", "text", "content") if value.get(k)), None), depth + 1)


def codex(s: Log, row: dict) -> None:
    p, at = row.get("payload"), when(row.get("timestamp"))
    if not isinstance(p, dict) or not at:
        return
    kind = p.get("type") if row.get("type") == "event_msg" else row.get("type")
    if kind == "session_meta":
        s.session_id, s.cwd = str(p.get("id") or ""), s.cwd or str(p.get("cwd") or "")
        s.skip = p.get("thread_source") == "subagent" or isinstance(p.get("source"), dict)
    elif kind == "turn_context":
        s.model = str(p.get("model") or s.model)
        s.touch(at, False)
    elif kind == "task_complete":
        error = p.get("error")
        code = error.get("codex_error_info") if isinstance(error, dict) else None
        s.finish(at, "limit" if code == "usage_limit_exceeded" else "failed" if error else "done")
    elif kind == "turn_aborted":
        s.finish(at, "interrupted")
    else:
        s.touch(at, kind == "task_started")
        item = p.get("item")
        if kind == "item_completed" and isinstance(item, dict) and item.get("type") == "McpToolCall":
            s.used(item.get("server"), at)
        if kind == "item_completed" and isinstance(item, dict) and item.get("type") == "McpToolCall" \
                and item.get("server") == "thinklayer" and item.get("tool") == "start_run":
            s.started(item.get("result"))


def claude(s: Log, row: dict) -> None:
    at, msg = when(row.get("timestamp")), row.get("message")
    for c in msg.get("content") if at and row.get("type") == "assistant" and isinstance(msg, dict) and isinstance(msg.get("content"), list) else ():
        if isinstance(c, dict) and c.get("type") == "tool_use" and str(c.get("name")).startswith("mcp__"):
            s.used(c["name"].split("__")[1], at)
    if row.get("type") not in ("user", "assistant") or row.get("isSidechain") or not at or not isinstance(msg, dict):
        return
    s.session_id, s.cwd = str(row.get("sessionId") or s.session_id), s.cwd or str(row.get("cwd") or "")
    content = msg.get("content")
    blocks = [c for c in content if isinstance(c, dict)] if isinstance(content, list) else []
    text = content if isinstance(content, str) else "".join(str(c.get("text") or "") for c in blocks if c.get("type") == "text")
    if row["type"] == "user":
        if text.startswith("[Request interrupted"):
            return s.finish(at, "interrupted")
        s.touch(at, True)
        for c in blocks:
            if c.get("type") == "tool_result" and s.calls.pop(c.get("tool_use_id"), None) and not c.get("is_error"):
                s.started(c.get("content"))
        return None
    if row.get("isApiErrorMessage"):
        limit = row.get("error") == "rate_limit" and re.search(r"\blimit\b.*\bresets?\b", text, re.I | re.S)
        return s.finish(at, "limit" if limit else "failed")
    # 마지막 응답이 여러 줄로 나뉘어 적히면 같은 번호가 이어진다. 새 구간이 아니다.
    if s.last_message and s.last_message == msg.get("id") and s.turns and s.turns[-1].result:
        s.turns[-1].ended_at = max(s.turns[-1].ended_at, at)
        return None
    s.model = str(msg.get("model") or s.model)
    s.touch(at, True)
    for c in blocks:
        if c.get("type") == "tool_use" and c.get("name") == "mcp__thinklayer__start_run":
            s.calls[c.get("id")] = True
    if msg.get("stop_reason") == "end_turn":
        s.last_message = str(msg.get("id") or "")
        s.finish(at, "done")
    return None


def roots() -> dict[str, tuple[Path, Callable[[Log, dict], None]]]:
    """에이전트별 기록 위치와 해석 방법. 새 에이전트는 여기에 한 줄을 더한다."""
    home = Path.home()
    return {
        "codex": (Path(os.environ.get("CODEX_HOME") or home / ".codex") / "sessions", codex),
        "claude": (Path(os.environ.get("CLAUDE_CONFIG_DIR") or home / ".claude") / "projects", claude),
    }


def read(s: Log, apply: Callable[[Log, dict], None]) -> None:
    """지난번 이후 추가된 온전한 줄만 읽는다. 쓰는 중인 마지막 줄은 다음에 읽는다."""
    if s.path.stat().st_size <= s.offset:
        return
    with s.path.open("rb") as f:
        f.seek(s.offset)
        data = f.read()
    end = data.rfind(b"\n") + 1
    for line in data[:end].splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            apply(s, row)
    s.offset += end


def image(path: str) -> tuple[str, bytes] | None:
    """이 컴퓨터의 그림 파일만 읽는다. 네트워크 경로를 열면 접속 정보가 나갈 수 있다."""
    if path.startswith(("\\\\", "//")) or not os.path.isabs(path):
        return None
    try:
        with open(path, "rb") as f:
            data = f.read(MAX_IMAGE + 1)
    except (OSError, ValueError):
        return None
    mime = next((m for head, m in MAGIC if data.startswith(head)), "image/webp" if data[:4] == b"RIFF" and data[8:12] == b"WEBP" else None)
    return (mime, data) if mime and len(data) <= MAX_IMAGE else None


class Collector:
    def __init__(self, studio: Studio):
        self.s, self.logs = studio, {}
        self.seen: dict[str, Any] = {}    # 마지막으로 성공한 수집의 요약
        self.error: dict[str, Any] | None = None
        self.thread: threading.Thread | None = None

    def scan(self) -> None:
        unread = self._read()
        with self.s.tx() as cur:
            ws = cur.execute("SELECT id FROM public.workspaces WHERE key = %s", [self.s.workspace]).fetchone()["id"]
            self._turns(cur, ws)
            self._screens(cur, ws)
        self.seen = {"at": datetime.now(UTC), **self._summary(unread)}

    def _summary(self, unread: dict[str, int]) -> dict:
        agents, uses = [], {}
        for agent, (root, _) in roots().items():
            logs = [x for x in self.logs.values() if x.agent == agent]
            talks = [x for x in logs if x.session_id and x.turns and not x.skip]
            agents.append({"agent": agent, "found": root.is_dir(), "files": len(logs), "unread": unread.get(agent, 0),
                           "collected": sum(bool(x.saved) for x in talks), "unlinked": sum(not x.saved for x in talks),
                           "last_at": max((x.turns[-1].ended_at for x in talks), default=None)})
            for x in logs:
                for name, at in x.uses.items():
                    seen = uses.setdefault(name, {})
                    seen[agent] = max(seen.get(agent, at), at)
        return {"agents": agents, "uses": uses}

    def _read(self) -> dict[str, int]:
        """읽지 못한 파일 수를 에이전트별로 돌려준다."""
        unread: dict[str, int] = {}
        since = (datetime.now(UTC) - timedelta(days=FIRST_DAYS)).timestamp()
        for agent, (root, apply) in roots().items():
            for path in root.rglob("*.jsonl") if root.is_dir() else ():
                try:
                    if path not in self.logs:
                        if path.stat().st_mtime < since:
                            continue
                        self.logs[path] = Log(agent, path)
                    read(self.logs[path], apply)
                except OSError:  # 잠기거나 옮겨진 파일은 다음에 다시 읽는다
                    unread[agent] = unread.get(agent, 0) + 1
        return unread

    def _turns(self, cur, ws: int) -> None:
        logs = [s for s in self.logs.values() if s.session_id and s.turns and not s.skip]
        claimed = {n for s in logs for t in s.turns for n, _ in t.runs}
        real = {(r["id"], r["started_at"]): r["project_id"] for r in cur.execute(
            "SELECT id, started_at, project_id FROM public.runs WHERE workspace_id = %s AND id = ANY(%s)", [ws, list(claimed)])}

        # 실행을 시작하지 않은 세션은 같은 폴더에서 가장 최근에 실행을 남긴 프로젝트의 것으로 본다.
        folders: dict[str, tuple[datetime, int]] = {}
        for s in logs:
            for key in (r for t in s.turns for r in t.runs if r in real):
                folders[folder(s.cwd)] = max(folders.get(folder(s.cwd), (key[1], real[key])), (key[1], real[key]))
        now = datetime.now(UTC)
        for s in logs:
            own = [real[r] for t in s.turns for r in t.runs if r in real]
            if not own and any(t.runs for t in s.turns):
                continue  # 다른 작업 공간이나 다른 DB에 실행을 남긴 대화
            project = own[0] if own else folders.get(folder(s.cwd), (None, None))[1]
            if project is None:
                continue
            for t, start, end, project, runs in segments(s.turns, real, project):
                result = ("done" if end < t.ended_at else t.result) or ("interrupted" if now - t.ended_at > IDLE else "running")
                row = (project, end, result, t.model or s.model, runs)
                if s.saved.get(start) == row:
                    continue
                # 갈라진 대화는 앞부분이 복사되므로 처음 가져온 세션의 것만 둔다.
                cur.execute(
                    "INSERT INTO studio.agent_turns AS a (workspace_id, agent, session_id, started_at, project_id, ended_at, result, model, run_ids) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (workspace_id, agent, started_at) DO UPDATE SET project_id = excluded.project_id, "
                    "ended_at = excluded.ended_at, result = excluded.result, model = excluded.model, run_ids = excluded.run_ids "
                    "WHERE a.session_id = excluded.session_id", [ws, s.agent, s.session_id, start, *row])
                s.saved[start] = row

    @staticmethod
    def _screens(cur, ws: int) -> None:
        rows = cur.execute(
            "SELECT e.id, e.project_id, x.side, e.data->>x.side AS path FROM public.events e CROSS JOIN (VALUES ('before'), ('after')) x(side) "
            "WHERE e.workspace_id = %s AND e.kind = 'ui_change' AND e.created_at > %s AND e.data->>x.side IS NOT NULL "
            "AND NOT EXISTS (SELECT 1 FROM studio.screens c WHERE c.event_id = e.id AND c.side = x.side)",
            [ws, datetime.now(UTC) - LOST]).fetchall()
        for r in rows:
            if found := image(r["path"]):
                cur.execute("INSERT INTO studio.screens (workspace_id, project_id, event_id, side, mime, sha256, image) VALUES (%s,%s,%s,%s,%s,%s,%s) "
                            "ON CONFLICT DO NOTHING", [ws, r["project_id"], r["id"], r["side"], found[0], hashlib.sha256(found[1]).hexdigest(), found[1]])

    def start(self) -> Callable[[], None]:
        """뒤에서 되풀이해 모은다. 돌려준 함수를 부르면 멈춘다."""
        stop = threading.Event()
        self.thread = threading.Thread(target=self._loop, args=[stop], name="collector", daemon=True)
        self.thread.start()
        return stop.set

    def _loop(self, stop: threading.Event) -> None:
        failed = ""
        review = None
        while not stop.is_set():
            try:
                self.scan()
                if not stop.is_set() and (review is None or not review.is_alive()):
                    review = threading.Thread(target=ai_review.scan, args=[self.s, stop], daemon=True, name="ai-review")
                    review.start()
                failed = ""
            except Exception as e:  # 수집이 멈춰도 화면은 계속 써야 한다
                self.error = {"type": type(e).__name__, "at": datetime.now(UTC)}
                if failed != type(e).__name__:
                    failed = type(e).__name__
                    print(f"에이전트 실행 수집 실패: {failed}. 다시 시도합니다.", flush=True)
                for s in self.logs.values():
                    s.saved.clear()  # 되돌려진 저장을 다시 한다
            stop.wait(EVERY_SECONDS)


def segments(turns: list[Turn], real: dict, project: int | None) -> Iterator[tuple[Turn, datetime, datetime, int, list[int]]]:
    """구간을 프로젝트별로 나눈다. 한 요청에서 다른 프로젝트의 실행을 시작하면 그 시각에서 자른다.

    다른 작업 공간의 실행을 시작한 뒤부터 이 작업 공간의 실행을 다시 시작할 때까지는 뺀다.
    """
    for t in turns:
        project = real.get(t.runs[0]) if t.runs else project
        start, runs = t.started_at, []
        for run in t.runs:
            if real.get(run) != project:
                cut = min(max(run[1], start), t.ended_at)
                if cut > start and project is not None:
                    yield t, start, cut, project, runs
                start, project, runs = cut, real.get(run), []
            runs.append(run[0])
        if project is not None:
            yield t, start, t.ended_at, project, runs


def folder(cwd: str) -> str:
    return cwd.replace("\\", "/").rstrip("/").lower()
