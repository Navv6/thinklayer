"""사람이 쓰는 명령. 승인과 프로젝트 등록은 여기에서만 한다."""

import argparse
import getpass
import json
import os
import subprocess
import sys

import psycopg

from . import db
from .redact import redact
from .render import context_markdown
from .store import FINAL_STATUSES, Store, StoreError


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="thinklayer")
    ap.add_argument("-w", "--workspace", default=os.environ.get("THINKLAYER_WORKSPACE", "navv6"))
    sub = ap.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("db", help="데이터베이스 관리").add_subparsers(dest="action", required=True)
    d.add_parser("migrate")
    d.add_parser("agent-login", help="에이전트 접속 정보 발급(다시 실행하면 교체)").add_argument(
        "--name", default="thinklayer_agent_local")

    w = sub.add_parser("workspace", help="작업 공간").add_subparsers(dest="action", required=True)
    w.add_parser("list")
    a = w.add_parser("add")
    a.add_argument("key")
    a.add_argument("--name", required=True)
    a.add_argument("--kind", choices=["internal", "client"], required=True)

    p = sub.add_parser("project", help="프로젝트").add_subparsers(dest="action", required=True)
    p.add_parser("list")
    a = p.add_parser("add")
    a.add_argument("key")
    a.add_argument("--name", required=True)
    a.add_argument("--kind", choices=["infra", "product", "client"], required=True)
    a.add_argument("--repo")

    i = sub.add_parser("item", help="요구사항·제약·결정·선호").add_subparsers(dest="action", required=True)
    a = i.add_parser("propose")
    a.add_argument("project")
    a.add_argument("kind", choices=["requirement", "constraint", "decision", "preference"])
    a.add_argument("key")
    a.add_argument("--title", required=True)
    a.add_argument("--content", required=True)
    a.add_argument("--rationale", default="")
    a.add_argument("--alternative", action="append", default=[])
    a.add_argument("--source", default="")
    a.add_argument("--retire", action="store_true")
    for name in ("approve", "reject"):
        a = i.add_parser(name)
        a.add_argument("project")
        a.add_argument("key")
        a.add_argument("revision", type=int)
        a.add_argument("--reason", default="")
    a = i.add_parser("history")
    a.add_argument("project")
    a.add_argument("key")

    a = sub.add_parser("context", help="프로젝트 현황")
    a.add_argument("project")
    a.add_argument("--task")
    a.add_argument("--json", action="store_true")
    a = sub.add_parser("check-handoff", help="에이전트 간 인계가 기록상 완료되었는지 판정")
    a.add_argument("project")
    a.add_argument("task_ref")
    a = sub.add_parser("search", help="작업 공간 전체 검색")
    a.add_argument("query")
    a.add_argument("--project")
    sub.add_parser("gaps", help="Curio 학습 주제 후보")
    a = sub.add_parser("finish", help="중단된 실행을 직접 종료")
    a.add_argument("project")
    a.add_argument("run_id", type=int)
    a.add_argument("status", choices=FINAL_STATUSES)
    a.add_argument("--summary", required=True)
    a.add_argument("--next", default="")
    a = sub.add_parser("replay", help="실패의 재현 명령을 현재 폴더에서 실행하고 결과를 기록")
    a.add_argument("project")
    a.add_argument("failure_id", type=int)
    a.add_argument("--yes", action="store_true", help="명령을 확인했으며 실행에 동의")
    a.add_argument("--timeout", type=int, default=600)
    sub.add_parser("mcp", help="에이전트용 MCP 서버 실행")
    a = sub.add_parser("studio", help="업무·실측 관리 화면 실행")
    a.add_argument("--port", type=int, default=8787)
    a.add_argument("--tailscale-host", help="휴대폰에서 열 이 컴퓨터의 Tailscale 주소(기기.네트워크.ts.net)")
    a.add_argument("--demo", action="store_true", help="둘러보기용 예시를 넣고 실행")
    return ap


def _windows_command_missing(command: str, stderr: str) -> bool:
    if not stderr:
        return False
    # cmd /c는 없는 명령에도 1을 반환한다. Windows 표시 언어에 맞는 오류 문구를 얻는다.
    shell = os.environ.get("COMSPEC") or os.path.join(os.environ["SystemRoot"], "System32", "cmd.exe")

    def diagnostic(probe: str) -> str:
        return subprocess.run(
            [shell, "/d", "/c", probe], capture_output=True,
            text=True, errors="replace", check=False,
        ).stderr.strip()

    # ?는 Windows 파일 이름에 쓸 수 없다.
    prefix, marker, suffix = diagnostic("?").partition("?")
    if marker and suffix and stderr.endswith(suffix) and prefix in stderr[:-len(suffix)]:
        return True
    if "\\" in command or "/" in command:
        missing_path = diagnostic(r"cd .\__thinklayer_missing_directory__")
        return bool(missing_path and stderr.endswith(missing_path))
    return False


def _replay(store: Store, args) -> int:
    failure = store.get_failure(args.project, args.failure_id)
    command = failure["reproduce"]
    if not command:
        raise StoreError("INCOMPLETE", "이 실패에는 재현 명령이 없습니다.")
    print(f"재현 명령: {command}\n실행 위치: {os.getcwd()}", file=sys.stderr)
    if not args.yes:
        print("에이전트가 기록한 명령입니다. 확인한 뒤 --yes를 붙여 실행하세요.", file=sys.stderr)
        return 2
    try:
        done = subprocess.run(command, shell=True, capture_output=True, text=True, errors="replace",
                              timeout=args.timeout, check=False)
    except subprocess.TimeoutExpired:
        raise StoreError("INCOMPLETE", "시간이 초과되어 결과를 기록하지 않았습니다.") from None
    except OSError as e:
        if os.name != "nt":
            raise
        raise StoreError("INCOMPLETE", f"명령을 실행하지 못해 기록하지 않았습니다: {e}") from None
    if os.name == "nt":
        missing = done.returncode == 1 and _windows_command_missing(command, done.stderr.rstrip())
    else:
        missing = done.returncode in (126, 127)
    if missing:
        raise StoreError("INCOMPLETE", f"명령을 실행하지 못해 기록하지 않았습니다: {done.stderr.strip()[-300:]}")
    passed = done.returncode == 0
    output = redact(done.stdout + done.stderr)[-4000:]
    event = store.record_event(
        args.project, "verification", "재현 명령 통과" if passed else "실패 재현됨", failure_id=args.failure_id,
        outcome="passed" if passed else "failed", reproduce=command,
        data={"exit_code": done.returncode, "output": output})
    print(json.dumps({"event_id": event["id"], "exit_code": done.returncode,
                      "result": "passed" if passed else "reproduced"}, ensure_ascii=False))
    return 0


def _run(args) -> int:
    if args.cmd == "mcp":
        from .mcp_server import main as mcp_main
        mcp_main()
        return 0
    url = os.environ.get("THINKLAYER_DATABASE_URL")
    if not url:
        raise StoreError("CONFIG", "환경 변수 THINKLAYER_DATABASE_URL이 필요합니다.")
    if args.cmd == "db":
        if args.action == "migrate":
            print("\n".join(db.migrate(url)) or "이미 최신입니다.")
        else:
            print(db.create_agent_login(url, args.name))
        return 0

    if args.cmd == "studio":
        from .studio import demo, web
        actor = os.environ.get("THINKLAYER_ACTOR", getpass.getuser())
        if args.demo:
            studio = web.Studio(url, args.workspace, actor)
            studio.ensure_workspace()
            demo.load(studio)
        try:
            remote = web.tailnet_host(args.tailscale_host) if args.tailscale_host else None
        except ValueError as e:
            raise StoreError("INVALID", str(e)) from e
        web.serve(url, args.workspace, actor, args.port, remote)
        return 0

    store = Store(url, args.workspace, os.environ.get("THINKLAYER_ACTOR", getpass.getuser()), "human")
    match args.cmd, getattr(args, "action", None):
        case "workspace", "list":
            result = store.list_workspaces()
        case "workspace", "add":
            result = Store(url, args.key, store.actor, "human").add_workspace(args.name, args.kind)
        case "project", "list":
            result = store.list_projects()
        case "project", "add":
            result = store.add_project(args.key, args.name, args.kind, args.repo)
        case "item", "propose":
            result = store.propose_item(args.project, args.kind, args.key, args.title, args.content, args.rationale,
                                        args.alternative, args.source, args.retire)
        case "item", "history":
            result = store.item_history(args.project, args.key)
        case "item", decision:
            result = store.decide_item(args.project, args.key, args.revision, decision == "approve", args.reason)
        case "context", _:
            result = store.get_context(args.project, args.task)
            if not args.json:
                print(context_markdown(result), end="")
                return 0
        case "check-handoff", _:
            result = store.check_handoff(args.project, args.task_ref)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0 if result["passed"] else 1
        case "search", _:
            result = store.search(args.query, args.project)
        case "gaps", _:
            result = store.knowledge_gaps()
        case "finish", _:
            result = store.finish_run(args.project, args.run_id, args.status, args.summary, args.next)
        case _:
            return _replay(store, args)
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0


def main() -> None:
    try:
        sys.exit(_run(_parser().parse_args()))
    except (StoreError, ValueError, RuntimeError) as e:
        sys.exit(f"오류 {e}")
    except psycopg.OperationalError as e:
        sys.exit(f"오류 DB_UNAVAILABLE: {e}")
