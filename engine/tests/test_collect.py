"""에이전트 실행 자동 수집과 화면 비교. 세션 기록은 실제 형식의 구조만 옮긴 가상 내용이다."""

import json
import secrets
import threading
import time
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from starlette.testclient import TestClient

from thinklayer.store import Store, StoreError
from thinklayer.studio.collect import Collector
from thinklayer.studio.core import Studio
from thinklayer.studio.web import create_app

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20
SECRET = "대화에만 있는 문장"
MIN = timedelta(minutes=1)


@pytest.fixture
def env(urls, tmp_path, monkeypatch):
    owner, agent = urls
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    (tmp_path / "codex/sessions").mkdir(parents=True)
    (tmp_path / "claude/projects").mkdir(parents=True)
    with psycopg.connect(owner) as conn:
        conn.execute("TRUNCATE studio.agent_turns, studio.screens, studio.projects CASCADE")
    s = Studio(owner, f"collect-{secrets.token_hex(4)}", "owner")
    s.ensure_workspace()
    Store(owner, s.workspace, "owner", "human").add_project("lib", "가상 도서관", "product")
    c = TestClient(create_app(s, "k"), base_url="http://127.0.0.1:8787", cookies={"studio_8787": "k"})
    made = c.post("/api/projects", json={"title": "도서관"}).json()
    return s, Store(agent, s.workspace, "claude"), c, tmp_path, made


def begin(env, run, minutes):
    """실행이 minutes분 전에 시작한 것으로 바꾸고 MCP가 돌려준 응답을 만든다."""
    at = datetime.now(UTC) - minutes * MIN
    with env[0].tx() as cur:
        cur.execute("UPDATE public.runs SET started_at = %s WHERE id = %s", [at, run["id"]])
    return at, json.dumps({"id": run["id"], "status": "running", "started_at": str(at)})


def write(path, rows, mode="w"):
    with path.open(mode, encoding="utf-8") as f:
        f.writelines(json.dumps({**row, "timestamp": at.isoformat().replace("+00:00", "Z")}) + "\n" for at, row in rows)


def claude(session, cwd, kind, content, **message):
    return {"type": kind, "sessionId": session, "cwd": cwd, "isSidechain": False, "message": {"role": kind, "content": content, **message}}


def claude_log(path, session, cwd, at, reply, mode="w"):
    write(path, [
        (at, claude(session, cwd, "user", SECRET)),
        (at, claude(session, cwd, "assistant", [{"type": "tool_use", "id": "t1", "name": "mcp__thinklayer__start_run", "input": {}}], id="m1", model="claude-x")),
        (at, claude(session, cwd, "user", [{"type": "tool_result", "tool_use_id": "t1", "content": json.dumps({"result": reply})}])),
        (at + 10 * MIN, claude(session, cwd, "assistant", [{"type": "text", "text": "끝"}], id="m2", model="claude-x", stop_reason="end_turn")),
    ], mode)


def codex(kind, payload):
    return {"type": kind, "payload": payload}


def codex_log(path, session, cwd, at, end, reply=None, source="user"):
    rows = [(at, codex("session_meta", {"id": session, "cwd": cwd, "thread_source": source})), (at, codex("event_msg", {"type": "task_started"})),
            (at, codex("turn_context", {"cwd": cwd, "model": "gpt-x"}))]
    if reply:
        rows.append((at, codex("event_msg", {"type": "item_completed", "item": {
            "type": "McpToolCall", "server": "thinklayer", "tool": "start_run", "result": {"structuredContent": {"result": reply}}}})))
    write(path, [*rows, (at + 20 * MIN, codex("event_msg", {"type": "task_complete", **end}))])


def test_collects_both_agents(env):
    s, worker, c, tmp, made = env
    url = f"/api/projects/{made['project_id']}"
    a = worker.start_run("lib", "대출 화면")
    b = worker.start_run("lib", "이어서 시험", continues_run_id=a["id"])
    cwd = "C:\\work\\lib"
    at, reply = begin(env, a, 120)
    limit = {"error": {"codex_error_info": "usage_limit_exceeded"}}
    codex_log(tmp / "codex/sessions/a.jsonl", "cx", cwd, at, limit, reply)
    at, reply = begin(env, b, 60)
    log = tmp / "claude/projects/b.jsonl"
    claude_log(log, "cl", "c:/work/lib/", at, reply)
    # 기록하지 않은 같은 폴더의 대화는 모으고, 관계없는 폴더와 하위 에이전트는 모으지 않는다
    codex_log(tmp / "codex/sessions/c.jsonl", "none", cwd, at, {})
    codex_log(tmp / "codex/sessions/d.jsonl", "other", "C:\\private", at + MIN, {})
    codex_log(tmp / "codex/sessions/e.jsonl", "sub", cwd, at + 2 * MIN, {}, source="subagent")
    worker.finish_run("lib", b["id"], "blocked", "시험 환경 없음", "환경 준비")

    collector = Collector(s)
    collector.scan()
    home = c.get("/api/home?period=30d").json()
    assert home["unlinked"] == [{"key": "lib", "name": "가상 도서관"}]
    assert home["agent_hours"] == pytest.approx(50 / 60, abs=0.02)
    assert c.get(url).json()["collected"] == []

    assert c.patch(url, json={"engine_key": "없음"}).status_code == 404
    assert c.patch(url, json={"engine_key": "lib"}).is_success
    assert c.get("/api/home?period=30d").json()["unlinked"] == []
    doc = c.get(url).json()
    got = {x["session_id"]: x for x in doc["collected"]}
    assert set(got) == {"cx", "cl", "none"}
    assert (got["cx"]["result"], got["cl"]["result"], got["none"]["result"]) == ("handed_off", "blocked", "unrecorded")
    assert got["cl"]["records"][0]["next_step"] == "환경 준비" and got["cl"]["model"] == "claude-x" and got["none"]["records"] == []
    assert doc["metrics"]["agent_hours"] == pytest.approx(50 / 60, abs=0.02)

    # 다시 읽어도 늘지 않고, 이어진 대화는 새 구간만 더한다. 쉬는 시간은 세지 않는다
    now = datetime.now(UTC)
    write(log, [(now - 6 * MIN, claude("cl", cwd, "user", "계속")), (now, claude("cl", cwd, "assistant", [], id="m3"))], "a")
    collector.scan()
    Collector(s).scan()
    x = next(x for x in c.get(url).json()["collected"] if x["session_id"] == "cl")
    assert (x["turns"], x["result"], x["hours"]) == (2, "running", pytest.approx(16 / 60, abs=0.02))
    with s.tx() as cur:
        assert SECRET not in str(cur.execute("SELECT * FROM studio.agent_turns").fetchall())


def test_ignores_runs_of_other_databases(env):
    """번호만 같고 시작 시각이 다르면 다른 작업 공간이나 DB의 실행이다."""
    s, worker, _, tmp, _ = env
    at, reply = begin(env, worker.start_run("lib", "대출"), 30)
    claude_log(tmp / "claude/projects/a.jsonl", "x", "C:/x", at, reply.replace(str(at), str(at + MIN)))
    Collector(s).scan()
    with s.tx() as cur:
        assert not cur.execute("SELECT 1 FROM studio.agent_turns WHERE session_id = 'x'").fetchone()


def test_long_silence_is_not_work(env):
    s, worker, _, tmp, _ = env
    at, reply = begin(env, worker.start_run("lib", "대출"), 300)
    path = tmp / "claude/projects/a.jsonl"
    claude_log(path, "x", "C:/x", at, reply)
    later = at + 100 * MIN
    write(path, [(later, claude("x", "C:/x", "user", "a")), (later + 5 * MIN, claude("x", "C:/x", "assistant", [], id="n1")),
                 (later + 90 * MIN, claude("x", "C:/x", "assistant", [], id="n2", stop_reason="end_turn"))], "a")
    Collector(s).scan()
    with s.tx() as cur:
        rows = cur.execute("SELECT result, ended_at - started_at AS t FROM studio.agent_turns WHERE session_id = 'x' ORDER BY started_at").fetchall()
    assert [(r["result"], r["t"]) for r in rows] == [("done", 10 * MIN), ("interrupted", 5 * MIN), ("done", 0 * MIN)]


def test_other_workspace_and_second_project(env):
    """다른 작업 공간의 대화는 빼고, 한 요청에서 두 프로젝트를 다루면 시간과 기록을 나눈다."""
    s, worker, c, tmp, made = env
    owner = Store(s.url, s.workspace, "owner", "human")
    owner.add_project("two", "둘째", "product")
    client = Store(s.url, f"{s.workspace}-c", "owner", "human")
    client.add_workspace("고객", "client")
    client.add_project("job", "외주", "client")
    c.patch(f"/api/projects/{made['project_id']}", json={"engine_key": "lib"})
    first, second = worker.start_run("lib", "도서관 일"), worker.start_run("two", "둘째 일")
    at, reply = begin(env, first, 60)
    cut, reply2 = begin(env, second, 54)
    path = tmp / "claude/projects/a.jsonl"
    claude_log(path, "x", "C:/x", at, reply)
    rows = [json.loads(line) for line in path.read_text("utf-8").splitlines()]
    call = claude("x", "C:/x", "assistant", [{"type": "tool_use", "id": "t2", "name": "mcp__thinklayer__start_run", "input": {}}], id="m3", model="claude-x")
    done = claude("x", "C:/x", "user", [{"type": "tool_result", "tool_use_id": "t2", "content": json.dumps({"result": reply2})}])
    write(path, [(at, r) for r in rows[:3]] + [(cut, call), (cut, done), (at + 10 * MIN, rows[3])])
    theirs, reply3 = begin(env, Store(s.url, client.workspace, "claude").start_run("job", "고객 일"), 30)
    claude_log(tmp / "claude/projects/b.jsonl", "client", "C:/x", theirs, reply3)
    # 한 요청에서 고객 일로 넘어가면 그때부터는 내부 시간이 아니다
    third, fourth = worker.start_run("lib", "섞인 일"), Store(s.url, client.workspace, "claude").start_run("job", "섞인 고객 일")
    at4, reply4 = begin(env, third, 20)
    cut4, reply5 = begin(env, fourth, 15)
    mixed = tmp / "claude/projects/c.jsonl"
    claude_log(mixed, "mixed", "C:/x", at4, reply4)
    rows = [json.loads(line) for line in mixed.read_text("utf-8").splitlines()]
    done = claude("mixed", "C:/x", "user", [{"type": "tool_result", "tool_use_id": "t2", "content": json.dumps({"result": reply5})}])
    write(mixed, [(at4, r) for r in rows[:3]] + [(cut4, {**call, "sessionId": "mixed"}), (cut4, done), (at4 + 10 * MIN, rows[3])])
    for _ in range(2):
        Collector(s).scan()
    got = c.get(f"/api/projects/{made['project_id']}").json()["collected"]
    assert [(x["session_id"], [r["goal"] for r in x["records"]], round(x["hours"] * 60)) for x in got] == [
        ("mixed", ["섞인 일"], 5), ("x", ["도서관 일"], 6)]
    assert [x["key"] for x in c.get("/api/home?period=30d").json()["unlinked"]] == ["two"]


def test_screens(env):
    s, worker, c, tmp, made = env
    url = f"/api/projects/{made['project_id']}"
    c.patch(url, json={"engine_key": "lib"})
    for name, body in (("1.png", PNG), ("2.png", PNG + b"2"), ("note.png", SECRET.encode())):
        (tmp / name).write_bytes(body)

    def change(title, **data):
        return worker.record_event("lib", "ui_change", title, data={"screen": "홈", "size": "360x780", **data})
    with pytest.raises(StoreError, match="data.after"):
        worker.record_event("lib", "ui_change", "경로 없음", data={"screen": "홈"})
    change("처음", after=str(tmp / "1.png"))
    change("버튼 키움", after=str(tmp / "2.png"))
    change("그림 아님", after=str(tmp / "note.png"), before="\\\\host\\share\\a.png")
    Collector(s).scan()
    (tmp / "2.png").unlink()
    last, second, first = c.get(url).json()["screens"]
    assert first["before"] is None and second["before"] == first["after"]
    assert last["before"] is None and last["after"] is None
    (tmp / "3.png").write_bytes(PNG + b"3")
    change("직전 화면을 읽지 못함", after=str(tmp / "3.png"))
    Collector(s).scan()
    assert c.get(url).json()["screens"][0]["before"] is None
    r = c.get(f"/api/screens/{second['after']}")
    assert r.content == PNG + b"2" and r.headers["content-type"] == "image/png"
    other = Studio(s.url, "collect-other", "owner")
    other.ensure_workspace()
    spy = TestClient(create_app(other, "k"), base_url="http://127.0.0.1:8787", cookies={"studio_8787": "k"})
    assert spy.get(f"/api/screens/{second['after']}").status_code == 404


def test_runs_with_the_app(env):
    """실제 Studio는 CLI 대신 create_app을 바로 띄운다. 그때도 수집이 켜지고, 끄면 멈춘다."""
    s, worker, _, tmp, _ = env
    at, reply = begin(env, worker.start_run("lib", "대출"), 30)
    claude_log(tmp / "claude/projects/a.jsonl", "auto", "C:/x", at, reply)
    with TestClient(create_app(s, "k"), base_url="http://127.0.0.1:8787", cookies={"studio_8787": "k"}) as c:
        end = time.monotonic() + 10
        while not c.get("/api/home?period=30d").json()["unlinked"] and time.monotonic() < end:
            time.sleep(0.05)
        assert c.get("/api/home?period=30d").json()["unlinked"]
    end = time.monotonic() + 5
    while any(t.name == "collector" for t in threading.enumerate()) and time.monotonic() < end:
        time.sleep(0.05)
    assert not any(t.name == "collector" for t in threading.enumerate())


def test_agent_cannot_read_collected(urls):
    for table in ("agent_turns", "screens", "fixed_costs"):
        with psycopg.connect(urls[1]) as conn, pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(f"SELECT 1 FROM studio.{table}")
