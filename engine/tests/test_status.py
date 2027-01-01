"""상태 화면. 문제를 숨기지 않고, 점검이 실제 서버를 켜고, 임시 계정을 남기지 않는지 확인한다."""
import sys
import tomllib
from pathlib import Path

import psycopg
import pytest

from test_collect import MIN, begin, claude, claude_log, codex, codex_log, env, write  # noqa: F401
from thinklayer.store import Store
from thinklayer.studio import status
from thinklayer.studio.collect import Collector


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(status, "_probed", {})


def texts(doc):
    return " / ".join(p["text"] for p in doc["problems"])


def test_collector_state_and_last_use(env, monkeypatch):  # noqa: F811
    s, worker, c, tmp, _ = env
    at, reply = begin(env, worker.start_run("lib", "대출"), 30)
    log = tmp / "claude/projects/a.jsonl"
    claude_log(log, "a", "C:/lib", at, reply)
    write(log, [(at + 11 * MIN, claude("a", "C:/lib", "assistant", [{"type": "tool_use", "id": "k", "name": "mcp__knowledge-mcp__search_knowledge", "input": {"query": "비밀 질문"}}], id="m9"))], "a")
    write(tmp / "codex/sessions/b.jsonl", [(at, codex("session_meta", {"id": "b", "cwd": "D:/other"})), (at, codex("event_msg", {"type": "task_started"})),
          (at + MIN, codex("event_msg", {"type": "item_completed", "item": {"type": "McpToolCall", "server": "knowledge", "tool": "list_sources"}}))])
    assert c.get("/api/status").json()["collector"]["state"] == "stopped"  # 시작하지 않은 수집을 정상으로 보지 않는다

    k = Collector(s)
    k.scan()
    monkeypatch.setattr(k, "thread", type("T", (), {"is_alive": lambda self: True})())
    doc = status.overview(s, k)
    agents = {a["agent"]: a for a in doc["collector"]["agents"]}
    assert doc["collector"]["state"] == "ok" and doc["problems"] == []
    assert (agents["claude"]["collected"], agents["claude"]["unlinked"], agents["codex"]["collected"], agents["codex"]["unlinked"]) == (1, 0, 0, 1)
    use = {x["name"]: {u["agent"]: u["at"] for u in x["last_use"]} for x in doc["servers"]}
    assert use["knowledge"] == {"claude": at + 11 * MIN, "codex": at + MIN} and use["thinklayer"] == {"claude": at} and use["data"] == {}
    assert "비밀 질문" not in str(doc) and str(tmp) not in str(doc)

    real = Path.stat
    monkeypatch.setattr(Path, "stat", lambda p, **kw: (_ for _ in ()).throw(PermissionError()) if p.name == "b.jsonl" else real(p, **kw))
    k.scan()
    assert {a["agent"]: a["unread"] for a in k.seen["agents"]} == {"claude": 0, "codex": 1}
    monkeypatch.undo()


def test_collector_failure_is_shown(env, monkeypatch):  # noqa: F811
    s, *_ = env
    k = Collector(s)
    monkeypatch.setattr(k, "scan", lambda: 1 / 0)
    stop = k.start()
    for _ in range(100):
        if k.error:
            break
        k.thread.join(0.05)
    doc = status.overview(s, k)
    assert doc["collector"]["state"] == "failed" and "ZeroDivisionError" in texts(doc)
    stop()


def test_database_and_sources(env, tmp_path):  # noqa: F811
    s, _, c, *_ = env
    data = tmp_path / "a.csv"
    data.write_text("a\n1\n")
    for key, place in (("gone", str(data)), ("web", "https://example.com/x?key=secret")):
        assert c.post("/api/mcp/sources", json={"area": "data", "key": key, "name": key, "location": place}).is_success
    doc = c.get("/api/status").json()
    assert doc["database"]["ok"] and doc["database"]["missing"] == [] and {x["key"]: x["ok"] for x in doc["sources"]} == {"gone": True, "web": None}
    data.unlink()
    doc = c.get("/api/status").json()
    assert "'gone' 자료를 찾을 수 없습니다" in texts(doc) and "secret" not in str(doc)
    with psycopg.connect(s.url) as conn:
        old = conn.execute("DELETE FROM schema_migrations WHERE name LIKE '0010%' RETURNING name, sha256").fetchone()
        conn.execute("INSERT INTO schema_migrations (name, sha256) VALUES ('9999_new.sql', 'x')")
    try:
        doc = c.get("/api/status").json()
        assert doc["database"]["missing"] == [old[0]] and doc["database"]["newer"] == ["9999_new.sql"]
        assert "DB 업데이트 1개" in texts(doc) and "새 버전" in texts(doc)
    finally:
        with psycopg.connect(s.url) as conn:
            conn.execute("DELETE FROM schema_migrations WHERE name = '9999_new.sql'")
            conn.execute("INSERT INTO schema_migrations (name, sha256) VALUES (%s, %s)", old)
    broken = type(s)("postgresql://x:x@127.0.0.1:1/x?connect_timeout=2", s.workspace, "owner")
    doc = status.overview(broken, Collector(s))
    assert doc["database"] == {"ok": False} and [p["area"] for p in doc["problems"]] == ["database"]


def test_probe_starts_servers_and_leaves_no_account(env, monkeypatch):  # noqa: F811
    s, _, c, *_ = env
    Store(s.url, s.workspace, "owner", "human").add_project("p2", "둘", "product")
    module = {n: "thinklayer.mcp_server" if n == "thinklayer" else f"{n}_mcp.server" for n in status.SERVERS}
    fake = {n: ([sys.executable, "-c", f"from {m} import main; main()"], v, t) for (n, (_, v, t)), m in zip(status.SERVERS.items(), module.values())}
    fake["data"] = ([sys.executable, "-c", "raise SystemExit(1)"], *fake["data"][1:])
    fake["business"] = (["no-such-command-xyz"], *fake["business"][1:])
    fake["project"] = (fake["project"][0], "9.9.9", fake["project"][2])
    monkeypatch.setattr(status, "SERVERS", fake)
    monkeypatch.setattr(status, "find", lambda name: name if name == sys.executable else None)
    assert c.get("/api/status").json()["servers"][0]["probe"] is None
    assert c.post("/api/status/probe", json={}).json() == {"ok": False}
    doc = c.get("/api/status").json()
    got = {x["name"]: x["probe"] for x in doc["servers"]}
    assert [n for n, p in got.items() if p["ok"]] == ["thinklayer", "project", "knowledge", "evaluation"], got
    assert got["knowledge"]["version"] == fake["knowledge"][1] and got["knowledge"]["tools"] == 4
    assert "Project MCP가 이 Studio와 다른 버전" in texts(doc) and "Data MCP가 점검에 응답하지" in texts(doc)
    assert "Business" not in texts(doc)  # 설치하지 않은 서버는 문제로 세지 않는다
    with psycopg.connect(s.url) as conn:
        assert not conn.execute("SELECT 1 FROM pg_roles WHERE rolname LIKE 'thinklayer_check_%%'").fetchone()


def test_expected_versions_match_packages():
    root = Path(__file__).parents[2]
    for n, (_, want, _) in status.SERVERS.items():
        folder = "engine" if n == "thinklayer" else f"{n}-mcp"
        assert tomllib.loads((root / folder / "pyproject.toml").read_text(encoding="utf8"))["project"]["version"] == want
