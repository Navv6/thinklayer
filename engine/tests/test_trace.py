from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from starlette.testclient import TestClient

from thinklayer.store import Store
from thinklayer.studio import ai_review
from thinklayer.studio.core import Studio
from thinklayer.studio.web import create_app


def test_trace(urls, monkeypatch):
    owner, agent = urls
    s = Studio(owner, "trace-test", "human")
    s.ensure_workspace()
    human = Store(owner, s.workspace, "tester", "human")
    human.add_project("library", "가상 도서관", "product")
    worker = Store(agent, s.workspace, "test")
    worker.propose_item("library", "requirement", "report", "보고서", "합계 6을 출력")
    c = TestClient(create_app(s, "fixture"), base_url="http://127.0.0.1:8787", cookies={"studio_8787": "fixture"})
    rid = c.post("/api/projects", json={"title": "시험"}).json()["run_id"]
    tasks = f"/api/runs/{rid}/tasks"

    def new():
        tid = c.post(tasks, json={"title": "보고서 생성"}).json()["id"]
        return f"{tasks}/{tid}/trace"

    path = new()
    plan_path = f"/api/runs/{rid}/plan"
    assert c.post(plan_path, json={}).is_success
    assert c.post(plan_path + "/ai", json={"enabled": True}).is_success
    def attach(n, prev=None):
        attempt = worker.start_run("library", "합계", "task-1", f"dispatch-{n}", continues_run_id=prev)["id"]
        return dict(action="attach", project="library", attempt=attempt, requirement="report", revision=1, seconds=600, budget=100)

    first = attach(1)
    assert c.post(path,json=first).status_code == 409
    human.decide_item("library","report",1,True)
    assert c.post(path,json=first).is_success
    assert c.post(new(),json=first).status_code == 409
    assert c.patch("/api/tasks/"+path.split("/")[-2],json={"status":"done"}).status_code == 409
    a = first["attempt"]
    with s.tx() as cur:
        cur.execute("UPDATE public.runs SET started_at=now()-interval '16 minutes' WHERE id=%s", [a])
    report = c.get(path).json()
    assert report["limited"] and report["attempts"][0]["stale"]
    with s.tx() as cur:
        cur.execute("UPDATE public.runs SET started_at=now() WHERE id=%s", [a])
    worker.finish_run("library",a,"failed","중단","다시 실행")
    assert c.post(path,json=dict(action="apply",attempt=a,cost=10)).status_code == 409
    assert c.post(path,json=dict(action="close",attempt=a,cost=10)).is_success
    second = attach(2,a)
    assert c.post(path,json=second).is_success
    b = second["attempt"]
    with TemporaryDirectory() as tmp:
        artifact = Path(tmp)/"sum.txt"
        artifact.write_bytes(subprocess.check_output([sys.executable,"-c","print(sum([1,2,3]))"]))
        assert artifact.read_text().strip()=="6"
        worker.record_event("library","verification","합계 6 확인",run_id=b,outcome="passed",data={"artifact":artifact.name})
        worker.finish_run("library",b,"succeeded","합계 6")
        # 사람이 시도를 정산하기 전에도 검증을 읽되, 작업 완료 권한은 갖지 않는다.
        def assess(payload):
            assert "sum.txt" in payload and f"attempt:{b}" in payload
            return ai_review.Assessment(summary="합계 확인", findings=[
                ai_review.Finding(task=int(path.split("/")[-2]), verdict="match",
                                  reason="합계 6", sources=[f"attempt:{b}"])])
        monkeypatch.setattr(ai_review, "infer", assess)
        ai_review.process(s, rid)
        with s.tx() as cur:
            result = ai_review.latest(cur, rid, "ai_assessment")["after"]
            assert result["status"] == "ready" and result["findings"][0]["verdict"] == "match"
        apply = dict(action="apply",attempt=b,cost=91)
        assert c.post(path,json=apply).status_code == 409
        apply["cost"]=90
        assert c.post(path,json=apply).json()["status"]=="done"
        assert c.post(path,json=apply).status_code == 409
        assert c.get(path).json()["spent"]==100

    exhausted = new()
    previous = None
    for n in range(4):
        attempt = worker.start_run("library","재시도","task-2",f"retry-{n}",continues_run_id=previous)["id"]
        result = c.post(exhausted,json=first | {"attempt":attempt})
        worker.finish_run("library",attempt,"cancelled","중단 확인")
        if n == 3:
            assert result.status_code == 409
        else:
            assert result.is_success
            assert c.post(exhausted,json=dict(action="close",attempt=attempt,cost=1)).is_success
        previous = attempt
    assert len(c.get(exhausted).json()["attempts"]) == 3
