"""Only synthetic data and the isolated urls fixture."""
import asyncio
import json
import sys
from pathlib import Path

from mcp import Client, StdioServerParameters, stdio_client
from starlette.testclient import TestClient

from thinklayer.studio.core import Studio
from thinklayer.studio.web import create_app


def test_proposals(urls):
    owner, agent = urls
    studio = Studio(owner, "draft-test", "human")
    studio.ensure_workspace()
    c = TestClient(create_app(studio, "fixture"), base_url="http://127.0.0.1:8787", cookies={"studio_8787": "fixture"})
    ref = c.post("/api/projects", json={"title": "가상 도서관"}).json()
    path = f"/api/runs/{ref['run_id']}/drafts/bid"
    other = path.replace("/bid", "/delivery")
    source = dict(source="가상 예약 화면", origin="가상 공고")
    result = dict(evidence=["예약 화면"], requirements="예약", approach="웹", scope="결제 제외",
                  deliverables="화면", questions="인원?", assumptions="단일 지점", estimate="확인 필요", plan="검수")
    payload = dict(**ref, **source, expected_version=1, phase="bid", analysis=result, draft="검토용 초안")
    assert c.post(path, json=dict(**source, action="source", version=0)).is_success
    assert c.post(path, json={"action": "analyze", "version": 1}).status_code == 422

    async def scenario(workspace):
        params = StdioServerParameters(command=sys.executable, args=["-c", "from thinklayer.mcp_server import main; main()"],
                                       cwd=str(Path(__file__).resolve().parents[1] / "src"),
                                       env={"THINKLAYER_AGENT_URL": agent, "THINKLAYER_WORKSPACE": workspace})
        async with Client(stdio_client(params)) as client:
            async def submit(**changes):
                r = await client.call_tool("submit_studio_draft", {"submission": payload | changes})
                return r.is_error, r.content[0].text

            if workspace != studio.workspace:
                assert (await submit(expected_version=2))[0]
                return
            assert (await submit())[0]
            assert c.post(path, json=dict(**source, action="source", version=1, allow_import=True)).is_success
            payload["expected_version"] = 2
            await scenario("other-test")
            for bad in (dict(project_id=ref["project_id"]+1), dict(origin="다름"), dict(expected_version=1),
                        dict(analysis=result | {"evidence": ["없는 말"]}), dict(draft=" "), dict(phase="other")):
                assert (await submit(**bad))[0]
            attempts = await asyncio.gather(submit(), submit())
            assert sum(not failed for failed, _ in attempts) == 1
            error, text = next(item for item in attempts if not item[0])
            assert not error, text
            assert json.loads(text)["version"] == 3
            assert (await submit(expected_version=3))[0]
            assert c.get(path).json()["analysis"] == result
            edit = {"version": 3, "action": "edit", "draft": "검토 후 수정"}
            assert c.post(path, json=edit).is_success
            assert c.post(path, json=edit).status_code == 409
            assert (await submit(expected_version=4))[0]
            assert c.get(path).json()["draft"] == edit["draft"]
            assert c.get(other).json()["version"] == 0
            assert c.post(other, json=dict(**source, action="source", version=0, allow_import=True)).is_success
            assert not (await submit(phase="delivery", expected_version=1, draft="실행 계획"))[0]
            assert c.get(other).json()["draft"] == "실행 계획"
            assert c.get(path).json()["draft"] == edit["draft"]
            run = c.get(f"/api/projects/{ref['project_id']}").json()["run"]
            assert run["status"] == "plan" and run["contract_krw"] is None

    asyncio.run(scenario(studio.workspace))

    c.cookies.clear()
    assert c.get(path).status_code == 401
