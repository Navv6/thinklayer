import asyncio
import json
import os
import subprocess
import sys

import pytest
from mcp import Client, Implementation, StdioServerParameters, stdio_client

CLI = [sys.executable, "-c", "from thinklayer.cli import main; main()"]


def run(owner, ws, *args, **env):
    return subprocess.run([*CLI, "-w", ws, *args], capture_output=True, text=True, check=False,
                          env={**os.environ, "THINKLAYER_DATABASE_URL": owner, "THINKLAYER_ACTOR": "owner", **env})


def test_mcp_over_stdio(ws, urls):
    human, agent = ws

    async def scenario():
        params = StdioServerParameters(command=sys.executable, args=CLI[1:] + ["mcp"], env={
            **os.environ, "THINKLAYER_AGENT_URL": urls[1], "THINKLAYER_WORKSPACE": agent.workspace, "THINKLAYER_ACTOR": "codex"})
        async with Client(stdio_client(params)) as client:
            names = {t.name for t in (await client.list_tools()).tools}

            async def call(name, **args):
                r = await client.call_tool(name, args)
                return r.is_error, r.content[0].text

            _, text = await call("start_run", project="docent", goal="MCP 시험", task_ref="task_mcp")
            run_id = json.loads(text)["id"]
            refused = await call("finish_run", project="docent", run_id=run_id, status="succeeded", summary="끝")
            await call("propose_item", project="docent", kind="requirement", key="mobile", title="모바일", content="지원")
            await call("record_event", project="docent", kind="verification", title="t", outcome="passed", run_id=run_id)
            done = await call("finish_run", project="docent", run_id=run_id, status="succeeded", summary="끝")
            return names, refused, done

    names, refused, done = asyncio.run(scenario())
    assert not any("approve" in n or "decide" in n for n in names) and len(names) == 9 and "submit_studio_draft" in names
    assert refused[0] and "INCOMPLETE" in refused[1]
    assert not done[0]
    ctx = human.get_context("docent")
    assert ctx["runs"][0]["actor"] == "codex" and ctx["pending"][0]["proposed_by_kind"] == "agent"


def test_handoff_identified_by_client_name(ws, urls):
    """MCP를 한 번만 등록해도 접속한 도구 이름으로 두 에이전트를 구분한다."""
    human, agent = ws
    env = {**os.environ, "THINKLAYER_AGENT_URL": urls[1], "THINKLAYER_WORKSPACE": agent.workspace}
    env.pop("THINKLAYER_ACTOR", None)

    async def work(client_name, continues, status):
        params = StdioServerParameters(command=sys.executable, args=CLI[1:] + ["mcp"], env=env)
        async with Client(stdio_client(params), client_info=Implementation(name=client_name, version="1")) as client:
            async def call(name, **args):
                r = await client.call_tool(name, {"project": "docent", **args})
                assert not r.is_error, r.content[0].text
                return json.loads(r.content[0].text)

            run_id = (await call("start_run", goal="g", task_ref="t1", continues_run_id=continues))["id"]
            await call("record_event", kind="verification", title="t", outcome="passed", run_id=run_id)
            await call("finish_run", run_id=run_id, status=status, summary="s", next_step="n")
            return run_id

    check = (urls[0], human.workspace, "check-handoff", "docent", "t1")
    first = asyncio.run(work("claude-code", None, "handed_off"))
    assert run(*check).returncode == 1
    asyncio.run(work("codex-mcp-client", first, "succeeded"))
    done = run(*check)
    assert done.returncode == 0
    handoff = json.loads(done.stdout)["handoffs"][0]
    assert (handoff["from_actor"], handoff["to_actor"]) == ("claude", "codex")


def test_mcp_refuses_owner_credentials(ws, urls):
    r = run(urls[0], ws[0].workspace, "mcp", THINKLAYER_AGENT_URL=urls[0], THINKLAYER_WORKSPACE=ws[0].workspace)
    assert r.returncode != 0 and "에이전트용 접속 정보가 아닙니다" in r.stderr


def test_cli_approve_and_context(ws, urls):
    human, agent = ws
    agent.propose_item("docent", "requirement", "mobile", "모바일", "지원")
    key = human.workspace
    assert "**mobile v1**" in run(urls[0], key, "context", "docent").stdout
    assert run(urls[0], key, "item", "approve", "docent", "mobile", "1").returncode == 0
    assert human.item_history("docent", "mobile")[0]["decided_by"] == "owner"
    r = run(urls[0], key, "item", "approve", "docent", "mobile", "1")
    assert r.returncode == 1 and "CONFLICT" in r.stderr


@pytest.mark.parametrize("command,expected", [("exit 3", "open"), ("exit 0", "resolved")])
def test_replay(ws, urls, command, expected):
    human, agent = ws
    fid = agent.record_event("docent", "failure", "실패", reproduce=command)["id"]
    args = (urls[0], human.workspace, "replay", "docent", str(fid))
    assert run(*args).returncode == 2
    assert len(human.get_context("docent")["recent_events"]) == 1
    result = run(*args, "--yes")
    assert result.returncode == 0
    assert json.loads(result.stdout)["exit_code"] == (0 if expected == "resolved" else 3)
    assert human.get_failure("docent", fid)["state"] == expected
    assert human.get_context("docent")["recent_events"][0]["outcome"] == ("passed" if expected == "resolved" else "failed")


@pytest.mark.skipif(os.name != "nt", reason="cmd.exe 종료 코드")
@pytest.mark.parametrize("code", [1, 126, 127, 9009])
def test_replay_windows_exit_code(ws, urls, code):
    human, agent = ws
    command = f"echo error 1>&2 & cmd /d /c exit {code}"
    fid = agent.record_event("docent", "failure", "실패", reproduce=command)["id"]
    result = run(urls[0], human.workspace, "replay", "docent", str(fid), "--yes")
    assert result.returncode == 0
    assert json.loads(result.stdout)["exit_code"] == code
    assert human.get_context("docent")["recent_events"][0]["outcome"] == "failed"


@pytest.mark.parametrize("command", ["no-such-command-xyz", "echo ok && no-such-command-xyz",
                                     "no-such-directory-xyz/no-such-command-xyz"])
def test_replay_does_not_record_missing_command(ws, urls, command):
    human, agent = ws
    fid = agent.record_event("docent", "failure", "실패", reproduce=command)["id"]
    result = run(urls[0], human.workspace, "replay", "docent", str(fid), "--yes")
    assert result.returncode == 1 and "INCOMPLETE" in result.stderr
    assert len(human.get_context("docent")["recent_events"]) == 1
