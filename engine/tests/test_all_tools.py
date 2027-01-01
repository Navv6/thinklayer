"""Exercise every advertised MCP tool over stdio with isolated synthetic data."""
import asyncio
import json
import os
import sys
from contextlib import AsyncExitStack

from mcp import Client, StdioServerParameters, stdio_client
from test_mcp_servers import add, hub  # noqa: F401


def test_all_tools(hub, tmp_path):
    _, _, api, (url, workspace) = hub
    ref = api("POST", "/projects", {"title": "Demo"})
    path = f"/projects/{ref['project_id']}"
    api("PATCH", path, {"engine_key": "docent"})
    live = bool(os.getenv("TL_TEST_INSTALLED"))
    api("PATCH", path + "/project-mcp", {"project": "docent", "share_plan": True,
                                         "repo": "Navv6/thinklayer" if live else None})
    api("PATCH", "/mcp" + path, {"evaluation": True})
    base = f"/runs/{ref['run_id']}"
    api("POST", base + "/tasks", {"title": "Reserve"})
    src = dict(source="Reserve rooms", origin="fixture")
    api("POST", base + "/drafts/bid", dict(**src, action="source", version=0, allow_import=True))
    analysis = dict.fromkeys("requirements approach scope deliverables questions assumptions estimate plan".split(), "fixture")
    draft = dict(**ref, **src, expected_version=1, phase="bid", analysis=analysis | {"evidence": ["Reserve"]}, draft="Test")
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "test.md").write_text("# Reservation\nReserve rooms", encoding="utf8")
    add(api, "knowledge", "notes", docs)
    csv = tmp_path / "rows.csv"
    csv.write_text("amount\n21\n42\n", encoding="utf8")
    add(api, "data", "rows", csv)
    api("PATCH", "/settings", {"simulation_enabled": True})
    sim = api("POST", "/projects", dict(title="Simulation", kind="simulation", customer_mode="scenario", scenario_key="EXT-001"))
    api("PATCH", f"/mcp/projects/{sim['project_id']}", {"business": "work"})

    async def exercise():
        expected, called = set(), set()
        async with AsyncExitStack() as stack:
            async def server(name):
                import shutil
                args = ["-m", name + "_mcp.server"] if name != "thinklayer" else [
                    "-c", "from thinklayer.mcp_server import main; main()"]
                command = sys.executable
                if live:
                    command = shutil.which("thinklayer" if name == "thinklayer" else name + "-mcp")
                    args = ["mcp"] if name == "thinklayer" else []
                params = StdioServerParameters(command=command, args=args, env={
                    "THINKLAYER_AGENT_URL": url, "THINKLAYER_WORKSPACE": workspace})
                client = await stack.enter_async_context(Client(stdio_client(params)))
                expected.update((name, t.name) for t in (await client.list_tools()).tools)

                async def invoke(tool, **kwargs):
                    response = await client.call_tool(tool, kwargs)
                    assert not response.is_error, (name, tool, response.content)
                    value = json.loads(response.content[0].text)
                    called.add((name, tool))
                    return value
                return invoke

            p = {"project": "docent"}
            t = await server("thinklayer")
            assert await t("list_projects")
            await t("propose_item", **p, kind="requirement", key="reserve", title="Reserve", content="Reserve rooms")
            assert await t("get_item_history", **p, key="reserve")
            run = (await t("start_run", **p, goal="Reserve"))["id"]
            await t("record_event", **p, run_id=run, kind="knowledge_gap", title="Reservation")
            await t("record_event", **p, run_id=run, kind="verification", title="Test", outcome="passed", reproduce="pytest")
            await t("finish_run", **p, run_id=run, status="succeeded", summary="OK")
            assert (await t("get_context", **p))["runs"][0]["status"] == "succeeded"
            assert await t("search_records", **p, query="Reserve")
            assert (await t("submit_studio_draft", submission=draft))["version"] == 2

            q = await server("project")
            assert await q("list_projects")
            doc = await q("get_project", **p)
            assert (await q("get_roadmap", **p))["total"] == 1
            assert (await q("daily_report", **p))["runs"]
            github = await q("get_github", **p)
            assert github["status"] == ("ok" if live else "unlinked")
            assert (await q("compare_reports", left=doc, right=doc))["same"]
            k = await server("knowledge")
            assert await k("list_sources")
            assert "Reserve rooms" in str(await k("read_document", source="notes", path="test.md"))
            assert "test.md" in str(await k("search_knowledge", query="Reservation"))
            assert await k("learning_topics", **p)
            e = await server("evaluation")
            assert (await e("evaluate_run", **p, run_id=run))["verdict"] == "self_verified"
            assert await e("get_quality", **p)
            assert await e("agent_performance", **p)
            assert await e("check_response", response="Reserve", context="Reserve rooms", must_include=["Reserve"])
            d = await server("data")
            assert await d("list_data")
            assert "amount" in str(await d("describe_data", source="rows"))
            assert "63" in str(await d("query_data", source="rows", sql="SELECT sum(amount) FROM data"))
            assert await d("check_data_quality", source="rows")
            b = await server("business")
            assert await b("list_engagements")
            assert "Simulation" in str(await b("get_engagement", run_id=sim["run_id"]))
            await b("engagement_history")
            assert called == expected and len(called) == 30
    asyncio.run(exercise())
