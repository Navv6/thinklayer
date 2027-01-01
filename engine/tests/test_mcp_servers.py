"""Knowledge, Evaluation, Data, Business MCP. 에이전트 계정으로 읽고 Studio와 같은 결과인지 확인한다."""
import asyncio
import json
import os
import sqlite3
import sys
from pathlib import Path

import psycopg
import pytest
from mcp import Client, StdioServerParameters, stdio_client
from starlette.testclient import TestClient

from business_mcp.service import Business
from data_mcp import service as data_service
from data_mcp.service import Data
from evaluation_mcp.service import Evaluation, check_response
from knowledge_mcp.service import Knowledge, sections
from thinklayer.store import Store
from thinklayer.studio.core import Studio
from thinklayer.studio.web import create_app

NAMES = ("business", "data", "evaluation", "knowledge")


@pytest.fixture
def hub(ws, urls):
    human, agent = ws
    studio = Studio(urls[0], human.workspace, "owner")
    client = TestClient(create_app(studio, "key", "laptop.tail1.ts.net"), base_url="http://127.0.0.1:8787", cookies={"studio_8787": "key"})

    def call(method, path, body=None, status=200):
        r = client.request(method, "/api" + path, json=body)
        assert r.status_code == status, r.text
        return r.json()
    call.client = client
    return human, agent, call, (urls[1], human.workspace)


def add(call, area, key, location, status=200, **kw):
    return call("POST", "/mcp/sources", {"area": area, "key": key, "name": key, "location": str(location), **kw}, status)


def other_workspace(urls, human):
    other = Store(urls[0], human.workspace + "-other", "owner", "human")
    other.add_workspace("다른 곳", "internal")
    other.add_project("docent", "다른 문서", "product")
    return other


def test_knowledge(hub, urls, tmp_path):
    human, agent, call, at = hub
    docs = tmp_path / "docs"
    (docs / ".hidden").mkdir(parents=True)
    (docs / "port.md").write_text("# 포트 충돌\n해결 방법은 번호 변경\n```sh\n# 제목 아님\n```\n## 다른 절\n내용", encoding="utf8")
    (docs / ".hidden" / "a.md").write_text("포트 충돌 숨김", encoding="utf8")
    (tmp_path / "secret.md").write_text("포트 충돌 바깥", encoding="utf8")
    add(call, "knowledge", "notes", docs, origin="직접 작성")
    add(call, "knowledge", "notes", docs, 409)
    add(call, "knowledge", "home", Path.home(), 422)
    add(call, "knowledge", "none", tmp_path / "none", 422)
    add(call, "knowledge", "relative", "docs", 422)

    run = agent.start_run("docent", "작업")["id"]
    failure = agent.record_event("docent", "failure", "포트 충돌로 시작 실패", run_id=run, reproduce="docker compose up")["id"]
    agent.record_event("docent", "fix", "번호를 15432로 바꿈", run_id=run, failure_id=failure)
    agent.record_event("docent", "knowledge_gap", "포트 충돌")
    human.propose_item("docent", "decision", "port", "기본 포트", "15432를 쓴다", rationale="충돌을 피한다")
    k = Knowledge(*at)
    assert not any(r["type"] == "decision" for r in k.search("15432")["results"])  # 확정 전
    human.decide_item("docent", "port", 1, True)

    found = k.search("포트 충돌")
    assert found["match"] == "all" and {r["type"] for r in found["results"]} == {"document", "decision", "failure", "knowledge_gap"}
    doc = next(r for r in found["results"] if r["type"] == "document")
    assert (doc["path"], doc["line"], doc["origin"]) == ("port.md", 1, "직접 작성")
    assert "15432로 바꿈" in next(r for r in found["results"] if r["type"] == "failure")["excerpt"]
    assert call("GET", "/mcp/knowledge?q=포트 충돌") == json.loads(json.dumps(found, default=lambda d: d.isoformat()))
    assert k.search("포트 없는단어")["match"] == "partial" and k.search("%")["match"] == "none"
    assert k.topics()[0]["documents"][0]["path"] == "port.md"
    assert [s[0] for s in sections("서문\n# 가\n~~~\n# 아님\n```\n~~~\n## 나 ##")] == ["", "가", "나"]

    assert k.document("notes", "port.md")["next_offset"] is None
    for path in ("../secret.md", ".hidden/a.md", str(tmp_path / "secret.md"), "없음.md"):
        with pytest.raises(ValueError):
            k.document("notes", path)
    with pytest.raises(ValueError):
        k.search("포트", ["비밀"])
    other = other_workspace(urls, human)
    assert Knowledge(at[0], other.workspace).search("포트 충돌")["match"] == "none"
    assert Knowledge(at[0], other.workspace).sources() == []
    (docs / "port.md").unlink()
    docs.joinpath(".hidden", "a.md").unlink()
    docs.joinpath(".hidden").rmdir()
    docs.rmdir()
    assert k.search("포트 충돌")["unavailable"] == ["notes"]  # 사라진 폴더를 빈 결과로 숨기지 않는다


def test_data(hub, urls, tmp_path, monkeypatch):
    human, _, call, at = hub
    path = tmp_path / "stock.csv"
    path.write_bytes("코드,가격,비고\n005930,70000,\n000660,,메모\n000660,,메모\n".encode("cp949"))
    add(call, "data", "stock", path, origin="시험 자료")
    d = Data(*at)
    got = d.query("stock", "SELECT 코드, 가격 FROM data ORDER BY 가격 DESC")
    assert got["rows"][0] == ["005930", 70000]  # 종목 코드의 앞자리 0을 지킨다
    assert got["provenance"]["origin"] == "시험 자료" and len(got["provenance"]["sha256"]) == 64
    q = d.quality("stock")
    assert q["duplicate_rows"] == 1 and q["columns"][1]["empty"] == 2 and q["columns"][1]["max"] == 70000
    assert call("GET", "/mcp/data/stock")["quality"] == q
    for bad in ("DELETE FROM data", "SELECT 1; SELECT 2", "ATTACH 'x.db' AS x", "PRAGMA table_info(data)", "SELECT load_extension('x')",
                "INSERT INTO data VALUES (1,2,3)", "CREATE TABLE x (a)", "SELECT 없는열 FROM data", "", "SELECT zeroblob(900000000)"):
        with pytest.raises(ValueError):
            d.query("stock", bad)
    monkeypatch.setattr(data_service, "SECONDS", 0.2)
    many = tmp_path / "many.csv"
    many.write_text("a\n" + "1\n" * 20_000)
    add(call, "data", "many", many)
    with pytest.raises(ValueError, match="멈췄습니다"):
        d.query("many", "SELECT count(*) FROM data a, data b, data c")
    monkeypatch.undo()
    assert d.query("many", "SELECT * FROM data", 10_000)["truncated"]

    db = tmp_path / "real.db"
    with sqlite3.connect(db) as conn:
        conn.execute('CREATE TABLE "a b" (x)')
        conn.executemany('INSERT INTO "a b" VALUES (?)', [(1,), ("글",), (b"12",)])
    conn.close()
    before = db.read_bytes()
    add(call, "data", "real", db)
    assert d.quality("real")["issues"] == ["x: 숫자와 문자가 섞임"]
    with pytest.raises(ValueError):
        d.query("real", 'DELETE FROM "a b"')
    assert db.read_bytes() == before

    (tmp_path / "n.json").write_text('{"items": [{"a": 1, "A": [1]}, {"a": 99999999999999999999}]}', encoding="utf8")
    add(call, "data", "nested", tmp_path / "n.json")
    assert d.describe("nested")["tables"][0]["sample"] == [[1, "[1]"], ["99999999999999999999", None]]
    (tmp_path / "bad.csv").write_text("a,b\n1\n")
    add(call, "data", "bad", tmp_path / "bad.csv")
    with pytest.raises(ValueError, match="2번째 줄"):
        d.describe("bad")
    call("GET", "/mcp/data/bad", status=422)

    for place in ("http://example.com/a", "https://user:pw@example.com/a", "file:///etc/passwd", "stock.csv", str(tmp_path)):
        add(call, "data", "wrong", place, 422)
    add(call, "data", "web", "https://example.com/v1?key=hidden")
    monkeypatch.setattr(data_service, "fetch", lambda url: (b'[{"a": 1}]', "2027-01-01T00:00:00+00:00"))
    web = d.query("web", "SELECT a FROM data")
    assert web["rows"] == [[1]] and "hidden" not in json.dumps([web, d.sources()])

    other = other_workspace(urls, human)
    with pytest.raises(ValueError):
        Data(at[0], other.workspace).describe("stock")
    row = next(s for s in call("GET", "/mcp")["sources"] if s["key"] == "stock")
    call("DELETE", f"/mcp/sources/{row['id']}", {})
    call("DELETE", f"/mcp/sources/{row['id']}", {}, 404)
    assert path.is_file() and "stock" not in [s["key"] for s in d.sources()]


def test_evaluation(hub, urls):
    human, agent, call, at = hub
    e = Evaluation(*at)
    run = agent.start_run("docent", "작업")["id"]
    assert e.run("docent", run)["verdict"] == "insufficient"
    agent.record_event("docent", "verification", "시험", run_id=run, outcome="passed", reproduce="pytest")
    agent.finish_run("docent", run, "succeeded", "끝")
    assert e.run("docent", run)["verdict"] == "self_verified"
    codex = Store(at[0], at[1], "codex")
    mine = codex.start_run("docent", "검토")["id"]
    codex.record_event("docent", "verification", "확인", run_id=mine, outcome="passed", reproduce="pytest", data={"reviews_run_id": run})
    assert e.run("docent", run)["verdict"] == "cross_verified"
    assert e.run("docent", mine)["verdict"] == "insufficient"  # 남을 확인한 결과는 자기 근거가 아니다
    codex.record_event("docent", "verification", "다시 확인", run_id=mine, outcome="failed", reproduce="pytest", data={"reviews_run_id": run})
    assert e.run("docent", run)["verdict"] == "failed"
    stats = {a["agent"]: a for a in e.agents("docent")}
    assert (stats["claude"]["reviewed"], stats["claude"]["review_failed"], stats["codex"]["reviewed"]) == (1, 1, 0)
    with pytest.raises(ValueError):
        e.run("atlas", run)

    ref = call("POST", "/projects", {"title": "안내"})
    base, share = f"/runs/{ref['run_id']}", f"/mcp/projects/{ref['project_id']}"
    call("PATCH", share, {"evaluation": True}, 422)  # 연결 전
    call("PATCH", f"/projects/{ref['project_id']}", {"engine_key": "docent"})
    first = call("POST", base + "/requirements", {"title": "조건", "acceptance": "확인"})
    call("POST", base + "/requirements", {"title": "시험 없는 조건"})
    test = call("POST", base + "/tests", {"title": "필수", "requirement_id": first["id"]})
    assert e.quality("docent") is None and agent.get_context("docent")["quality"] is None
    call("PATCH", share, {"evaluation": True})
    assert e.quality("docent")["summary"] == {"required": 1, "passed": 0, "failed": 0, "not_run": 1}
    call("POST", f"/tests/{test['id']}/results", {"result": "pass", "reviewer": "나", "evidence": "화면"})
    q = e.quality("docent")
    assert [r["state"] for r in q["requirements"]] == ["passed", "untested"] and q["verdict"] == "insufficient"
    assert call("GET", share + "/quality")["quality"] == json.loads(json.dumps(q, default=str))
    assert agent.get_context("docent")["quality"]["gaps"] == [q["requirements"][1]["id"]]
    call("POST", f"/tests/{test['id']}/results", {"result": "fail", "reviewer": "나"})
    assert e.quality("docent", ref["run_id"])["verdict"] == "failed"
    with pytest.raises(ValueError):
        e.quality("atlas", ref["run_id"])
    assert Evaluation(at[0], other_workspace(urls, human).workspace).quality("docent") is None
    call("PATCH", f"/projects/{ref['project_id']}", {"engine_key": "atlas"})
    assert e.quality("atlas") is None  # 연결을 바꾸면 공유가 꺼진다

    bad = check_response("매출은 1,200원이고 30% 늘었다", "매출 1200원", ["출처"], ["늘었다"])
    assert bad == {**bad, "passed": False, "unsupported_numbers": ["30"], "missing": ["출처"], "forbidden": ["늘었다"]}
    assert check_response("1,200원", "1200")["passed"]
    with pytest.raises(ValueError):
        check_response("답", " ")


def test_business(hub, urls):
    human, agent, call, at = hub
    b = Business(*at)
    call("PATCH", "/settings", {"simulation_enabled": True})
    ref = call("POST", "/projects", {"title": "성적서", "kind": "simulation", "customer_mode": "scenario", "scenario_key": "EXT-001",
                                     "contract_krw": 777_001, "budget_krw": 55_003, "target_hours": 5})
    plain = call("POST", "/projects", {"title": "내부"})
    share = f"/mcp/projects/{ref['project_id']}"
    call("PATCH", f"/mcp/projects/{plain['project_id']}", {"business": "work"}, 422)
    assert b.engagements() == []
    with pytest.raises(ValueError):
        b.engagement(ref["run_id"])
    call("POST", f"/runs/{ref['run_id']}/requirements", {"title": "기준 없는 범위"})
    call("POST", f"/runs/{ref['run_id']}/messages", {"body": "비밀 대화 문장", "client_key": "message-1"})
    call("PATCH", share, {"business": "work"})
    doc = b.engagement(ref["run_id"])
    text = json.dumps(doc, ensure_ascii=False)
    assert doc["simulated"] and doc["money"] is None and not any(x in text for x in ("777001", "55003", "delta_krw", "비밀 대화"))
    assert "인수 기준 없음: 기준 없는 범위" in doc["attention"]
    call("PATCH", share, {"business": "money"})
    assert b.engagement(ref["run_id"])["money"]["contract_krw"] is not None
    assert call("GET", "/mcp")["engagements"] == json.loads(json.dumps(b.engagements(), default=str))
    call("POST", f"/runs/{ref['run_id']}/status", {"to": "lost", "reason": "일정 부족"})
    past = b.history()
    assert past["simulation"]["reasons"][0]["reason"] == "일정 부족" and past["live"]["ended"] == 0
    assert b.engagements(active=True) == []
    assert Business(at[0], other_workspace(urls, human).workspace).engagements() == []
    client = Store(urls[0], human.workspace + "-client", "owner", "human")
    client.add_workspace("고객", "client")
    with psycopg.connect(urls[0]) as conn:  # 고객 작업 공간에는 공유 값이 켜져 있어도 나가지 않는다
        conn.execute("UPDATE studio.projects SET workspace_id=(SELECT id FROM workspaces WHERE key=%s) WHERE id=%s", [client.workspace, ref["project_id"]])
    assert Business(at[0], client.workspace).engagements() == []


def test_only_people_change_settings(hub, urls, tmp_path):
    human, agent, call, at = hub
    add(call, "knowledge", "notes", tmp_path)
    with psycopg.connect(urls[1]) as conn:
        conn.execute("SELECT set_config('thinklayer.workspace', %s, false)", [at[1]])
        for sql in ("INSERT INTO sources (workspace_id,area,key,name,kind,location) VALUES (1,'data','x','x','csv','x')",
                    "UPDATE sources SET location='x'", "DELETE FROM sources", "SELECT share_business FROM studio.projects"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
                conn.execute(sql)
    assert agent.get_context("docent")["sources"] == [{"area": "knowledge", "key": "notes", "name": "notes"}]
    remote = {"host": "laptop.tail1.ts.net"}
    ref = call("POST", "/projects", {"title": "휴대폰"})
    for method, path in (("POST", "/mcp/sources"), ("DELETE", "/mcp/sources/1"), ("PATCH", f"/mcp/projects/{ref['project_id']}")):
        assert call.client.request(method, "/api" + path, json={}, headers=remote).status_code in (401, 403)


def test_servers_run_on_their_own(hub, urls):
    human, _, _, at = hub
    root = Path(__file__).parents[2]
    copies = {(root / f"{n}-mcp/src/{n}_mcp/base.py").read_bytes() for n in NAMES}
    assert len(copies) == 1
    for n in NAMES:  # 다른 패키지에 기대지 않는다
        code = "".join(p.read_text(encoding="utf8") for p in (root / f"{n}-mcp/src").rglob("*.py"))
        assert not any(f"import {x}" in code or f"from {x}" in code for x in ("thinklayer", "project_mcp", *(f"{m}_mcp" for m in NAMES)))
    tools = {"business": ("list_engagements", {}), "data": ("list_data", {}), "evaluation": ("agent_performance", {"project": "docent"}),
             "knowledge": ("search_knowledge", {"query": "없음"})}

    async def read(name):
        env = {**os.environ, "THINKLAYER_AGENT_URL": at[0], "THINKLAYER_WORKSPACE": at[1]}
        async with Client(stdio_client(StdioServerParameters(command=sys.executable, args=["-m", f"{name}_mcp.server"], env=env))) as c:
            tool, args = tools[name]
            assert tool in {t.name for t in (await c.list_tools()).tools}
            r = await c.call_tool(tool, args)
            assert not r.is_error, r.content
            wrong = {"business": ("get_engagement", {"run_id": 1}), "data": ("query_data", {"source": "x", "sql": "SELECT 1"}),
                     "evaluation": ("evaluate_run", {"project": "x", "run_id": 1}), "knowledge": ("read_document", {"source": "x", "path": "x"})}[name]
            assert (await c.call_tool(*wrong)).is_error

    async def everything():
        await asyncio.gather(*map(read, NAMES))
    asyncio.run(everything())
    for cls in (Business, Data, Evaluation, Knowledge):
        cls(*at).check_agent()
        with pytest.raises(ValueError):
            cls(urls[0], at[1]).check_agent()
