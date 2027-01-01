"""watch.spec.ts가 쓰는 가상 에이전트 실행. 인자는 [Studio 포트, 시험 결과 폴더]."""
import json
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import psycopg
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from thinklayer.store import Store

port, out = int(sys.argv[1]), Path(sys.argv[2]).resolve()
url = make_conninfo(**{**conninfo_to_dict(os.environ["THINKLAYER_TEST_URL"]), "dbname": f"studio_e2e_{port}"})
with psycopg.connect(url) as conn:
    key = conn.execute("SELECT w.key FROM studio.projects p JOIN public.workspaces w ON w.id = p.workspace_id LIMIT 1").fetchone()[0]
Store(url, key, "owner", "human").add_project("library", "가상 도서관", "product")
worker = Store(url, key, "claude")
run = worker.start_run("library", "대출 버튼을 찾기 쉽게 바꾸기")
at = datetime.now(UTC) - timedelta(minutes=40)
with psycopg.connect(url) as conn:
    conn.execute("UPDATE public.runs SET started_at = %s WHERE id = %s", [at, run["id"]])
worker.record_event("library", "ui_change", "대출 버튼을 아래로 옮김", "엄지로 누르기 쉬운 자리다.", run["id"], data={
    "screen": "홈", "size": "360x780", "before": str(out / "before.png"), "after": str(out / "after.png")})
worker.finish_run("library", run["id"], "unverified", "버튼 위치를 바꿈", "실제 휴대폰에서 확인")
reviewer = Store(url, key, "codex")
check = reviewer.start_run("library", "대출 버튼 교차 검증")
reviewer.record_event("library", "verification", "버튼이 한 손에 닿음", run_id=check["id"], outcome="passed", reproduce="npm test", data={"reviews_run_id": run["id"]})

reply = json.dumps({"result": json.dumps({"id": run["id"], "status": "running", "started_at": str(at)})})
rows = [(0, "user", "가상 요청", {}), (0, "assistant", [{"type": "tool_use", "id": "t", "name": "mcp__thinklayer__start_run", "input": {}}], {"id": "a"}),
        (0, "user", [{"type": "tool_result", "tool_use_id": "t", "content": reply}], {}), (30, "assistant", [], {"id": "b", "stop_reason": "end_turn", "model": "claude-demo"})]
log = out / "agents/claude/projects/demo.jsonl"
log.parent.mkdir(parents=True, exist_ok=True)
log.write_text("".join(json.dumps({"type": kind, "sessionId": "demo", "cwd": "C:/work/library", "timestamp": (at + timedelta(minutes=m)).isoformat(),
                                   "message": {"role": kind, "content": content, **extra}}) + "\n" for m, kind, content, extra in rows), encoding="utf-8")
