"""Project MCP reads the same evidence as the Studio tab, via a separate stdio process."""
import asyncio
import json
import os
import sys
from datetime import datetime, timedelta

import psycopg
import pytest
from mcp import Client, Implementation, StdioServerParameters, stdio_client
from starlette.testclient import TestClient

from project_mcp import github
from project_mcp.service import Projects, SEOUL, compare
from thinklayer.studio.core import Studio
from thinklayer.studio.web import create_app


def connect(s, key, title):
    api = TestClient(create_app(s, "key"), base_url="http://127.0.0.1:8787", cookies={"studio_8787": "key"})
    ref = api.post("/api/projects", json={"title": title, "budget_krw": 123456}).json()
    path = f"/api/projects/{ref['project_id']}"
    assert api.patch(path, json={"engine_key": key}).is_success
    return api, path + "/project-mcp", ref["run_id"]


def test_scoped_and_shared(ws, urls):
    human, agent = ws
    api, path, rid = connect(Studio(urls[0], human.workspace, "owner"), "docent", "기획")
    project = Projects(urls[1], agent.workspace)
    project.check_agent()
    with pytest.raises(ValueError):
        Projects(urls[0], agent.workspace).check_agent()
    assert project.report("docent")["roadmap"] is None
    assert api.patch(path, json={"project": "docent", "repo": "https://other.invalid/x", "share_plan": True}).status_code == 422
    assert api.patch(path, json={"project": "atlas", "repo": None, "share_plan": True}).status_code == 409
    assert api.patch(path, json={"project": "docent", "repo": None, "share_plan": True}).is_success
    base = f"/api/runs/{rid}/"
    req = api.post(base+"requirements", json={"title": "조건", "acceptance": "확인"}).json()
    first = api.post(base+"tasks", json={"title": "기초", "requirement_id": req["id"]}).json()
    second = api.post(base+"tasks", json={"title": "응용", "priority": "high", "depends_on": first["id"]}).json()
    result = project.report("docent")
    assert result == api.get(path+f"?run={rid}").json()
    assert "budget_krw" not in json.dumps(result)
    plan = result["roadmap"]
    assert plan["requirements"][0]["acceptance"] == "확인"
    assert plan["tasks"][0]["id"] == second["id"] and plan["tasks"][0]["waiting"]
    assert plan["next"] == [first["id"]]
    assert agent.get_context("docent")["roadmap"]["next"][0]["id"] == first["id"]
    with pytest.raises(ValueError):
        project.report("atlas", rid)
    with project.read() as cur:
        assert cur.execute("SHOW transaction_read_only").fetchone()["transaction_read_only"] == "on"
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            cur.execute("SELECT * FROM studio.projects")
    other = Studio(urls[0], "project-other", "owner")
    other.ensure_workspace()
    from thinklayer.store import Store
    Store(urls[0], other.workspace, "owner", "human").add_project("docent", "other", "product")
    assert Projects(urls[1], other.workspace).report("docent")["roadmap"] is None
    assert TestClient(create_app(other, "key"), base_url="http://127.0.0.1:8787",
                      cookies={"studio_8787": "key"}).get(path+f"?run={rid}").status_code == 404
    assert api.patch(path.removesuffix("/project-mcp"), json={"engine_key": "atlas"}).is_success
    assert project.report("atlas")["roadmap"] is None


def test_stdio_clients_and_day(ws, urls):
    human, agent = ws
    human.propose_item("docent", "decision", "format", "형식", "CSV", rationale="표 형식을 유지한다")
    human.decide_item("docent", "format", 1, True)
    n = agent.start_run("docent", "작업")["id"]
    agent.record_event("docent", "verification", "시험", run_id=n, outcome="passed")
    agent.finish_run("docent", n, "succeeded", "검증")
    direct = Projects(urls[1], agent.workspace).report("docent")
    previous = (datetime.now(SEOUL).date() - timedelta(days=1)).isoformat()

    async def read(name):
        params = StdioServerParameters(command=sys.executable, args=["-m", "project_mcp.server"],
            env={**os.environ, "THINKLAYER_AGENT_URL": urls[1], "THINKLAYER_WORKSPACE": agent.workspace})
        async with Client(stdio_client(params), client_info=Implementation(name=name, version="test")) as c:
            assert {t.name for t in (await c.list_tools()).tools} == {
                "list_projects", "get_project", "get_roadmap", "get_github", "daily_report", "compare_reports"}
            async def call(tool, **kw):
                r = await c.call_tool(tool, kw)
                assert not r.is_error, r.content
                return json.loads(r.content[0].text)
            assert len(await call("list_projects")) == 2
            assert (await call("daily_report", project="docent", report_date=previous))["runs"] == []
            result = await call("get_project", project="docent")
            assert result["daily"]["runs"][0]["id"] == n and result["confirmed"][0]["title"] == "형식"
            assert (await call("compare_reports", left=direct, right=result))["same"]
            assert (await c.call_tool("get_project", {"project": "absent"})).is_error
            return result

    assert asyncio.run(read("claude-fixture")) == asyncio.run(read("codex-fixture")) == direct


def test_github_partial_and_comparison(monkeypatch):
    for raw in ("https://github.com@evil.tld/x/y", "a/..", "a/x?q=1", "file:///x", "owner/repo/issues"):
        assert github.repository(raw) is None
    assert github.repository("https://github.com/Org/repo.git") == "Org/repo"
    calls = []
    def fake(path):
        calls.append(path)
        if path == "Org/repo":
            return {"default_branch": "main", "private": False}
        if "/actions/" in path:
            raise OSError()
        if "/commits?" in path:
            return [{"sha":"abc", "commit":{"message":"제목\n본문", "committer":{"date":"today"}}}]
        return []
    monkeypatch.setattr(github, "_get", fake)
    monkeypatch.setattr(github, "_cache", {})
    g = github.snapshot("Org/repo")
    assert g["status"] == "partial" and g["commits"][0]["title"] == "제목"
    assert github.snapshot("Org/repo") == g and len(calls) == 5
    a = {"project": {}, "roadmap": None, "daily": {}, "confirmed": [], "github": g}
    assert compare(a, {**a, "github": {**g, "fetched_at": "other"}})["same"]
    assert compare(a, {**a, "confirmed": ["new"]})["changed"] == ["confirmed"]
    assert not compare(a, a)["github_complete"]
