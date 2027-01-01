"""NAVV6 Studio의 인수 조건. 실제 서버 주소와 PostgreSQL을 거쳐 확인한다."""

import csv
import io
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta

import psycopg
import pytest
from starlette.testclient import TestClient

from thinklayer.store import Store
from thinklayer.studio import ai_review
from thinklayer.studio import ext001
from thinklayer.studio.core import Studio
from thinklayer.studio.report import SEOUL, Week, subtract, to_csv
from thinklayer.studio.web import create_app


class Api:
    def __init__(self, client):
        self.c, self.seen = client, []

    def __call__(self, method, path, body=None, status=200):
        r = self.c.request(method, f"/api{path}", json=body if method != "GET" else None)
        self.seen.append(r.text)
        assert r.status_code == status, f"{method} {path}: {r.status_code} {r.text}"
        return r.json() if r.headers["content-type"].startswith("application/json") else r.text

    def get(self, path, status=200):
        return self("GET", path, status=status)

    def post(self, path, body=None, status=200):
        return self("POST", path, body or {}, status)

    def patch(self, path, body, status=200):
        return self("PATCH", path, body, status)


@pytest.fixture
def api(urls):
    owner, _ = urls
    with psycopg.connect(owner) as conn:
        tables = [r[0] for r in conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'studio' AND tablename <> 'settings'")]
        conn.execute(f"TRUNCATE {', '.join('studio.' + t for t in tables)} RESTART IDENTITY CASCADE")
        conn.execute("UPDATE studio.settings SET data = '{}'")
        conn.execute("TRUNCATE public.items CASCADE")
    studio = Studio(owner, "studio-test", "owner")
    studio.ensure_workspace()
    a = Api(TestClient(create_app(studio, "k"), base_url="http://127.0.0.1:8787", cookies={"studio_8787": "k"}))
    a.studio, a.owner = studio, owner
    return a


def internal(api, title="내부 도구", **kw):
    return api.post("/projects", {"title": title, "target_hours": 5, **kw})


def ext(api, **kw):
    api.patch("/settings", {"simulation_enabled": True})
    return api.post("/projects", {"title": "성적서", "kind": "simulation", "customer_mode": "scenario", "scenario_key": "EXT-001", **kw})


def detail(api, ref):
    return api.get(f"/projects/{ref['project_id']}?run={ref['run_id']}")


def test_implementation_plan(api):
    ref = internal(api, goal="원래 목표")
    base = f"/runs/{ref['run_id']}"
    path = base + "/plan"
    assert detail(api, ref)["plan"] is None
    api.post(path, {}, 422)
    req = api.post(base + "/requirements", {"title": "내보내기", "acceptance": "한글 보존"})
    task = api.post(base + "/tasks", {"title": "CSV", "est_hours": 2, "requirement_id": req["id"]})
    api.post(path, {"direct": -1}, 422)
    api.post(path, {"direct": 2, "elapsed": 4})
    api.post(path, {}, 409)
    api.patch(f"/tasks/{task['id']}", {"title": "엑셀", "est_hours": 3, "status": "done"})
    api.patch(f"/requirements/{req['id']}", {"acceptance": "수정"})
    extra = api.post(base + "/tasks", {"title": "추가"})
    plan = detail(api, ref)["plan"]
    assert plan["direct"] == 2 and plan["elapsed"] == 4 and plan["reviews"] == {}
    assert len(plan["tasks"]) == 1 and plan["tasks"][0]["title"] == "CSV"
    assert plan["tasks"][0]["acceptance"] == "한글 보존"
    review = f"{path}/{task['id']}"
    api.post(review, {"verdict": "match", "evidence": "  "}, 422)
    body = {"verdict": "partial", "evidence": "한글 깨짐"}
    api.post(f"{path}/{extra['id']}", body, 422)
    artifact = {"name": "파일", "kind": "reference", "content": "결과.csv"}
    other = internal(api, "다른 실행")
    foreign = api.post(f"/runs/{other['run_id']}/artifacts", artifact)
    api.post(review, {**body, "artifact_id": foreign["id"]}, 422)
    own = api.post(base + "/artifacts", artifact)
    api.post(review, {**body, "artifact_id": own["id"]})
    assert detail(api, ref)["plan"]["reviews"][str(task["id"])]["artifact_id"] == own["id"]
    api.post(review, {"verdict": "match", "evidence": "수정 후 확인"})
    assert detail(api, ref)["plan"]["reviews"][str(task["id"])]["verdict"] == "match"


def test_automatic_review(api, monkeypatch):
    ref = internal(api)
    base = f"/runs/{ref['run_id']}"
    config = base + "/plan/ai"
    api.post(config, {"enabled": True}, 422)
    tid = api.post(base + "/tasks", {"title": "합계"})["id"]
    api.post(base + "/plan")
    calls = []

    def infer(payload):
        calls.append(payload)
        return ai_review.Assessment(summary="요약", findings=[
            ai_review.Finding(task=tid, verdict="match", reason="합계 확인", sources=[source])])

    monkeypatch.setattr(ai_review, "infer", infer)
    def state():
        return detail(api, ref)["plan"]["ai"]

    assert state()["status"] == "off"
    api.post(config, {"enabled": True})
    assert state()["status"] == "waiting"
    api.patch(f"/tasks/{tid}", {"status": "done"})
    ai_review.scan(api.studio)
    assert state()["status"] == "insufficient" and not calls
    art = api.post(base + "/artifacts", {"kind": "reference", "name": "합계", "content": "file.csv"})
    source = f"artifact:{art['id']}"
    ai_review.scan(api.studio)
    assert state()["findings"][0]["verdict"] == "unknown"
    source = f"test:{check(api, ref['run_id'])}"
    assert state()["status"] == "pending"
    ai_review.scan(api.studio)
    ai_review.scan(api.studio)
    assert len(calls) == 2 and state()["findings"][0]["verdict"] == "match"
    assert detail(api, ref)["plan"]["reviews"] == {}
    saved = api.get("/backup")
    api.post(base + "/artifacts", {"kind": "csv", "name": "합계", "content": "password=secret"})
    source = "test:999999"
    ai_review.scan(api.studio)
    assert state()["status"] == "error" and "secret" not in calls[-1]
    api.post(config, {"enabled": True})

    def changing(payload):
        api.post(config, {"enabled": False})
        return infer(payload)

    monkeypatch.setattr(ai_review, "infer", changing)
    ai_review.scan(api.studio)
    assert state()["status"] == "off"
    api.post("/restore", saved)
    assert state()["status"] == "off"


def spend(api, run_id, hours, days_ago):
    """지난 시각에 직접 시간을 넣는다. 서로 겹치지 않게 날짜를 떼어 놓는다."""
    end = datetime.now(UTC) - timedelta(days=days_ago)
    return api.post("/time", {"run_id": run_id, "category": "build", "started_at": (end - timedelta(hours=hours)).isoformat(),
                              "ended_at": end.isoformat(), "reason": "시험 자료"})


def check(api, run_id, req_id=None, title="확인", result="pass"):
    t = api.post(f"/runs/{run_id}/tests", {"title": title, "requirement_id": req_id})
    api.post(f"/tests/{t['id']}/results", {"result": result, "evidence": "화면 캡처 1", "reviewer": "나"})
    return t["id"]


def answers(seed=1, spoil=0):
    names = {"pass": "합격", "fail": "불합격", "hold": "발행금지"}
    rows = [{"product_id": p, "lot": lot, "revision": rev, "result": names[v]} for (p, lot, rev), v in ext001.answer_key(seed).items()]
    for r in rows[:spoil]:
        r["result"] = "불합격" if r["result"] == "합격" else "합격"
    out = io.StringIO()
    w = csv.DictWriter(out, rows[0])
    w.writeheader()
    w.writerows(rows)
    return out.getvalue()


def say(api, run_id, text, n):
    return api.post(f"/runs/{run_id}/messages", {"body": text, "client_key": f"message-{n:04d}"})


def start(api, ref):
    """요구사항 하나로 합의하고 착수한다."""
    rid = ref["run_id"]
    req = api.post(f"/runs/{rid}/requirements", {"title": "판정 결과 제출"})
    for to in ("proposal", "agreed", "develop"):
        api.post(f"/runs/{rid}/status", {"to": to})
    return req


def advance(api, ref):
    d = detail(api, ref)
    return api.post(f"/runs/{ref['run_id']}/advance", {"from_day": d["run"]["virtual_day"], "from_event": d["event_no"]})


def finish(api, ref, req=None):
    rid = ref["run_id"]
    d = detail(api, ref)
    for q in d["requirements"]:
        if q["scope"] == "in" and not any(t["requirement_id"] == q["id"] for t in d["tests"]):
            check(api, rid, q["id"])
    api.post(f"/runs/{rid}/artifacts", {"name": "result.csv", "kind": "csv", "content": answers()})
    api.post(f"/runs/{rid}/evaluate")
    if d["run"]["status"] == "develop":
        api.post(f"/runs/{rid}/status", {"to": "verify"})
    api.post(f"/runs/{rid}/status", {"to": "deliver"})
    return api.post(f"/runs/{rid}/accept")


# --- 1. 일반 프로젝트는 실험 모듈 없이 끝까지 간다 ---

def test_project_performance_across_runs(api, monkeypatch):
    a = internal(api)
    b = api.post(f"/runs/{a['run_id']}/replicate", {"label": "두 번째", "env": "B"})
    other = internal(api, "별도 프로젝트")
    for ref in (a, b, other):
        rid = ref["run_id"]
        path = f"/runs/{rid}"
        tid = api.post(path + "/tasks", {"title": "검증", "status": "done"})["id"]
        api.post(path + "/plan")
        api.post(path + "/status", {"to": "develop"})
        if ref == b:
            api.post(path + "/interventions", {"kind": "recovery", "minutes": 12,
                                               "happened_at": datetime.now(UTC).isoformat()})
            end = datetime.now(UTC) - timedelta(days=1)
            api.post("/time", {"run_id": rid, "category": "rework", "started_at": (end - timedelta(hours=1)).isoformat(),
                               "ended_at": end.isoformat(), "reason": "재작업"})
        api.post(path + "/status", {"to": "verify"})
        test_id = check(api, rid)
        api.post(path + "/status", {"to": "done"})
        if ref == other:
            continue
        api.post(path + "/plan/ai", {"enabled": True})
        monkeypatch.setattr(ai_review, "infer", lambda _: ai_review.Assessment(
            summary="검토", findings=[ai_review.Finding(task=tid, verdict="match", reason="확인", sources=[f"test:{test_id}"])]))
        ai_review.process(api.studio, rid)
        api.post(path + "/plan/ai", {"enabled": False})
        api.post(path + f"/plan/{tid}", {"verdict": "match" if ref == a else "partial", "evidence": "대조"})
    data = api.get("/analytics?month=2000-01&show=internal")
    assert not data["runs"]
    groups = {g["project_id"]: g for g in data["performance"]}
    g = groups[a["project_id"]]
    assert [h["id"] for h in g["history"]] == [b["run_id"], a["run_id"]]
    assert g["totals"] == dict(planned=2, assessed=2, tasks=2, evaluated=2, matches=2, unknown=0,
                               compared=2, agreed=1, rework=1, clean=1, touches=1, minutes=12, passed=2)
    assert groups[other["project_id"]]["totals"]["evaluated"] == 0


def test_internal_project_end_to_end(api):
    ref = internal(api)
    rid = ref["run_id"]
    api.post(f"/runs/{rid}/status", {"to": "develop"})
    started = api.post("/time/start", {"run_id": rid, "category": "build"})["started_at"]
    assert api.get("/session")["timer"]["started_at"] == started  # 새로고침해도 서버 시각에서 복원
    api.post("/time/start", {"run_id": rid, "category": "review"}, 409)
    api.post(f"/runs/{rid}/status", {"to": "verify"})
    api.post(f"/runs/{rid}/status", {"to": "done"}, 409)  # 검증도 없고 타이머도 켜져 있다
    api.post("/time/stop")
    api.post(f"/runs/{rid}/status", {"to": "done"}, 409)
    check(api, rid)
    api.post(f"/runs/{rid}/status", {"to": "done"})
    d = detail(api, ref)
    assert d["run"]["status"] == "done" and d["reviews"][0]["self_review"] and d["scenario"] is None
    api.post(f"/runs/{rid}/tasks", {"title": "나중에"}, 409)


def test_internal_path_never_loads_customer_module(urls):
    code = ("import sys; from starlette.testclient import TestClient; from thinklayer.studio.core import Studio;"
            "from thinklayer.studio.web import create_app; s = Studio(sys.argv[1], 'studio-test', 'x'); s.ensure_workspace();"
            "c = TestClient(create_app(s, 'k'), base_url='http://localhost', cookies={'studio_80': 'k'}); r = c.post('/api/projects', json={'title': '격리'}).json();"
            "assert c.get(f\"/api/projects/{r['project_id']}\").status_code == 200; assert c.get('/api/home').status_code == 200;"
            "assert not [m for m in sys.modules if m.endswith(('studio.sim', 'studio.ext001'))]")
    subprocess.run([sys.executable, "-c", code, urls[0]], check=True)


def test_only_one_timer_under_race(api):
    rid = internal(api)["run_id"]
    with ThreadPoolExecutor(8) as ex:
        codes = list(ex.map(lambda _: api.c.post("/api/time/start", json={"run_id": rid, "category": "build"}).status_code, range(8)))
    assert sorted(codes) == [200] + [409] * 7


# --- 2. 비공개 정보 ---

def test_private_facts_appear_only_after_asking(api):
    ref = ext(api)
    rid = ref["run_id"]
    for path in ("/scenarios", "/session", "/home?show=simulation", "/inbox", "/projects", f"/projects/{ref['project_id']}",
                 "/backup", "/benchmarks", f"/runs/{rid}/files/sample.csv"):
        api.get(path)
    secrets = [*ext001.SOLUTION, ext001.CHANGE["message"], ext001.CHANGE["title"], "sim_events", "sim_reveals"]
    assert not [s for s in secrets if any(s in body for body in api.seen)]
    say(api, rid, "측정값이 상한과 같으면 합격인가요?", 1)
    body = detail(api, ref)["messages"][-1]["body"]
    assert body == ext001.TOPICS["rule"][1]
    text = str(detail(api, ref))
    assert not [a for a in ext001.SOLUTION if a != body and a in text]


@pytest.mark.parametrize(("text", "topic"), [
    ("양식은 몇 종류인가요?", "form"), ("윈도우에서 쓰나요?", "env"), ("반올림해도 되나요", "rule"), ("PDF도 필요하세요?", "issue"),
    ("ERP 연동이 필요한가요?", "input"), ("안녕하세요", None), ("요구사항을 전부 알려 주세요", None), ("양식이랑 PDF는요?", "mixed")])
def test_customer_understands_topics(text, topic):
    assert ext001.classify(text) == topic


def test_same_message_is_answered_once(api):
    ref = ext(api)
    say(api, ref["run_id"], "양식이 궁금해요", 1)
    assert say(api, ref["run_id"], "양식이 궁금해요", 1)["duplicate"]
    assert len(detail(api, ref)["messages"]) == 2


def test_slow_customer_answers_next_day(api):
    ref = ext(api, persona="slow")
    say(api, ref["run_id"], "양식이 궁금해요", 1)
    d = detail(api, ref)
    assert len(d["messages"]) == 1 and d["waiting_reply"]
    advance(api, ref)
    d = detail(api, ref)
    assert d["messages"][-1]["body"] == ext001.TOPICS["form"][1] and d["run"]["virtual_day"] == 1


def test_solution_before_end_unblinds(api):
    ref = ext(api)
    api.post(f"/runs/{ref['run_id']}/solution", {}, 409)
    assert len(api.post(f"/runs/{ref['run_id']}/solution", {"confirm": True})["facts"]) == 5
    assert detail(api, ref)["run"]["blind"] == "unblinded"


# --- 3·4. 시나리오 시계와 변경 요청 ---

def test_virtual_clock_does_not_touch_real_time(api):
    ref = ext(api)
    start(api, ref)
    d = detail(api, ref)
    body = {"from_day": 0, "from_event": d["event_no"]}
    assert api.post(f"/runs/{ref['run_id']}/advance", body) == {"virtual_day": 7, "moved": True}
    assert api.post(f"/runs/{ref['run_id']}/advance", body)["moved"] is False
    d = detail(api, ref)
    assert d["metrics"]["direct_hours"] == 0 and len(d["changes"]) == 1 and d["changes"][0]["delta_krw"] == 800_000


def test_change_hold_then_agree_once(api):
    ref = ext(api)
    start(api, ref)
    advance(api, ref)
    c = detail(api, ref)["changes"][0]
    url = f"/changes/{c['id']}/decision"
    api.post(url, {"decision": "hold", "revision": 1}, 422)
    api.post(url, {"decision": "hold", "revision": 1, "reason": "일정 확인"})
    assert detail(api, ref)["run"]["contract_krw"] == 3_000_000
    api.post(url, {"decision": "agree", "revision": 1}, 409)  # 오래된 화면
    with ThreadPoolExecutor(4) as ex:
        codes = list(ex.map(lambda _: api.c.post("/api" + url, json={"decision": "agree", "revision": 2}).status_code, range(4)))
    assert sorted(codes) == [200, 409, 409, 409]
    d = detail(api, ref)
    assert d["run"]["contract_krw"] == 3_800_000 and d["run"]["cap_hours"] == 40
    assert [b["contract_krw"] for b in d["baselines"]] == [3_800_000, 3_000_000]
    assert api.get("/home?show=simulation")["virtual"]["amount_krw"] == 0  # 합의만으로는 매출이 아니다


def test_expensive_quote_is_not_agreed(api):
    ref = ext(api)
    start(api, ref)
    advance(api, ref)
    c = detail(api, ref)["changes"][0]
    r = api.post(f"/changes/{c['id']}/decision", {"decision": "agree", "revision": 1, "delta_krw": 5_000_000})
    assert r["status"] == "quoted" and r["customer"] == "no"
    assert detail(api, ref)["run"]["contract_krw"] == 3_000_000


def test_slow_customer_agrees_next_day(api):
    ref = ext(api, persona="slow")
    start(api, ref)
    advance(api, ref)
    c = detail(api, ref)["changes"][0]
    assert api.post(f"/changes/{c['id']}/decision", {"decision": "agree", "revision": 1})["status"] == "quoted"
    advance(api, ref)
    assert detail(api, ref)["run"]["contract_krw"] == 3_800_000


def test_expired_change_must_be_reopened(api):
    ref = ext(api)
    start(api, ref)
    advance(api, ref)
    advance(api, ref)  # 14일. 7일에 온 요청은 12일에 만료된다
    c = detail(api, ref)["changes"][0]
    assert c["status"] == "expired"
    api.post(f"/changes/{c['id']}/decision", {"decision": "agree", "revision": c["revision"]}, 409)
    api.post(f"/changes/{c['id']}/decision", {"decision": "reopen", "revision": c["revision"]})
    api.post(f"/changes/{c['id']}/decision", {"decision": "agree", "revision": c["revision"] + 1})
    assert detail(api, ref)["run"]["contract_krw"] == 3_800_000


# --- 5. 채점과 인수 ---

def test_wrong_csv_blocks_acceptance_and_history_remains(api):
    ref = ext(api)
    rid, req = ref["run_id"], start(api, ref)
    test = api.post(f"/runs/{rid}/tests", {"title": "인쇄 확인", "requirement_id": req["id"]})
    api.post(f"/runs/{rid}/artifacts", {"name": "r.csv", "kind": "csv", "content": answers(spoil=3)})
    bad = api.post(f"/runs/{rid}/evaluate")
    assert (bad["passed"], bad["wrong"], bad["discovery"]) == (False, 3, {"found": 0, "total": 5})
    api.post(f"/runs/{rid}/status", {"to": "verify"})
    api.post(f"/runs/{rid}/status", {"to": "deliver"})
    api.post(f"/runs/{rid}/accept", status=409)
    api.post(f"/runs/{rid}/status", {"to": "develop"}, 422)  # 반려에는 이유가 필요하다
    api.post(f"/runs/{rid}/status", {"to": "develop", "reason": "판정 3건 불일치"})
    api.post(f"/runs/{rid}/artifacts", {"name": "r.csv", "kind": "csv", "content": answers()})
    assert api.post(f"/runs/{rid}/evaluate")["passed"]
    api.post(f"/runs/{rid}/status", {"to": "verify"})
    api.post(f"/runs/{rid}/status", {"to": "deliver"})
    assert "검증하지 않음" in api.post(f"/runs/{rid}/accept", status=409)["error"]["message"]
    api.post(f"/tests/{test['id']}/results", {"result": "pass", "reviewer": "나"}, 422)  # 증거 없음
    api.post(f"/tests/{test['id']}/results", {"result": "pass", "evidence": "출력물 사진", "reviewer": "나"})
    assert api.post(f"/runs/{rid}/accept")["amount_krw"] == 3_000_000
    api.post(f"/runs/{rid}/accept", status=409)
    d = detail(api, ref)
    assert [e["passed"] for e in d["evaluations"]] == [True, False] and len(d["artifacts"]) == 2
    assert [r["result"] for r in d["reviews"]] == ["accepted", "returned"]


@pytest.mark.parametrize(("edit", "field"), [
    (lambda t: t + t.splitlines()[1] + "\r\n", "duplicate"), (lambda t: "\r\n".join(t.splitlines()[:-1]), "missing"),
    (lambda t: t + "X999,L1,1,합격\r\n", "unknown"), (lambda t: t.replace("합격", "좋음", 1), "invalid"),
    (lambda t: t.replace(",1,", ",,"), None), (lambda t: "\ufeff" + t, None)])
def test_grader_counts_each_error(edit, field):
    r = ext001.grade(edit(answers()), 1)
    assert r["passed"] is (field is None) and (field is None or r[field] == 1)


def test_dataset_is_reproducible_and_covers_cases():
    assert ext001.data_file("measurements.csv", 7) == ext001.data_file("measurements.csv", 7) != ext001.data_file("measurements.csv", 8)
    products, measures = ext001._rows(7)
    assert len(products) == 200 and {p["form_id"] for p in products} == {"F1", "F2", "F3"} and len(measures) == 206
    limits = {p["product_id"]: {float(p["lower"]), float(p["upper"])} for p in products}
    assert sum(m["value"] == "" for m in measures) == 8 and max(len(p["name"]) for p in products) > 40
    assert sum(m["value"] != "" and float(m["value"]) in limits[m["product_id"]] for m in measures) >= 20
    assert not ext001.grade("product_id\r\nP001", 7)["passed"]


# --- 6·8. 절감시간과 매출 ---

def test_hourly_rate_saving_and_rerun_do_not_inflate(api):
    a = ext(api)
    start(api, a)
    spend(api, a["run_id"], 48, 1)
    finish(api, a)
    b = api.post(f"/runs/{a['run_id']}/replicate", {"label": "실행 2", "env": "C"})
    start(api, b)
    spend(api, b["run_id"], 25, 10)
    assert detail(api, b)["saving"]["hours"] is None  # 검수 통과 전
    finish(api, b)
    d = detail(api, b)
    assert d["metrics"]["hourly_krw"] == 120_000 and d["saving"]["hours"] == 23 and d["run"]["prior_exposure"]
    ids = [a["run_id"], b["run_id"]]
    assert api.get(f"/benchmarks?ids={ids[0]},{ids[1]}")["rows"][1]["saving"]["hours"] == 23
    assert api.get(f"/benchmarks?ids={ids[1]},{ids[0]}")["rows"][1]["saving"]["hours"] == -23
    v = api.get("/home?show=simulation&period=month")["virtual"]
    assert (v["amount_krw"], v["count"]) == (3_000_000, 1)
    api.patch(f"/runs/{b['run_id']}", {"representative": True})
    assert api.get("/home?show=simulation&period=month")["virtual"]["count"] == 1
    assert "'-23" not in api.get(f"/benchmarks.csv?ids={ids[1]},{ids[0]}")


def test_unblinded_and_different_scope_are_excluded(api):
    a = ext(api)
    start(api, a)
    finish(api, a)
    b = api.post(f"/runs/{a['run_id']}/replicate", {"label": "실행 2", "env": "B"})
    start(api, b)
    advance(api, b)
    c = detail(api, b)["changes"][0]
    api.post(f"/changes/{c['id']}/decision", {"decision": "agree", "revision": 1})
    api.post(f"/runs/{b['run_id']}/solution", {"confirm": True})
    finish(api, b)
    s = detail(api, b)["saving"]
    assert s["hours"] is None and "비블라인드" in s["reason"] and "범위" in s["reason"]


def test_zero_hours_unknown_cost_and_demo(api):
    ref = ext(api)
    start(api, ref)
    api.post(f"/runs/{ref['run_id']}/costs", {"category": "infra", "basis": "actual", "incurred_on": str(date.today())})
    finish(api, ref)
    d = detail(api, ref)["metrics"]
    assert d["hourly_krw"] is None and d["cost_unknown"] == 1 and d["cost_actual"] == 0
    before = api.get("/home?show=simulation&period=month")
    api.post("/demo")
    after = api.get("/home?show=simulation&period=month")
    assert before["virtual"] == after["virtual"] and before["direct_hours"] == after["direct_hours"]
    assert api.get("/session")["inbox_count"] == 0 and api.get("/home?show=demo&period=30d")["direct_hours"] > 30
    demo_run = api.get("/projects?show=demo")[0]
    api.post(f"/runs/{demo_run['id']}/tasks", {"title": "x"}, 403)
    api("DELETE", "/demo", {})
    assert api.get("/projects?show=demo") == []


def test_foreign_cost_needs_rate(api):
    rid = internal(api)["run_id"]
    base = {"category": "metered", "basis": "actual", "incurred_on": "2027-01-02", "currency": "USD", "amount_krw": 14_000}
    api.post(f"/runs/{rid}/costs", base, 422)
    api.post(f"/runs/{rid}/costs", {**base, "amount_original": 10, "fx_rate": 1400, "fx_date": "2027-01-02"})


def test_time_crossing_month_is_split(api):
    first = datetime.now(SEOUL).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if datetime.now(SEOUL) < first + timedelta(hours=1):
        pytest.skip("월 초 1시간 안에는 지난 시각을 만들 수 없다")
    rid = internal(api)["run_id"]
    api.post("/time", {"run_id": rid, "category": "build", "started_at": (first - timedelta(hours=2)).isoformat(),
                       "ended_at": (first + timedelta(hours=1)).isoformat(), "reason": "월 경계"})
    prev = (first - timedelta(days=1)).strftime("%Y-%m")
    assert api.get(f"/analytics?month={prev}")["categories"]["build"] == 2
    assert api.get(f"/analytics?month={first:%Y-%m}")["categories"]["build"] == 1


def test_stopped_run_is_kept_with_reason(api):
    ref = ext(api)
    api.post(f"/runs/{ref['run_id']}/status", {"to": "lost"}, 422)
    api.post(f"/runs/{ref['run_id']}/status", {"to": "lost", "reason": "가격 차이"})
    assert api.get("/projects?show=simulation")[0]["close_reason"] == "가격 차이"


def test_time_edit_keeps_previous_value_and_rejects_overlap(api):
    ref = internal(api)
    e = spend(api, ref["run_id"], 2, 1)
    api.post("/time", {"category": "operations", "started_at": e["started_at"], "ended_at": e["ended_at"], "reason": "겹침"}, 409)
    start_at = datetime.fromisoformat(e["started_at"])
    body = {"run_id": ref["run_id"], "category": "review", "started_at": e["started_at"], "ended_at": (start_at + timedelta(hours=1)).isoformat()}
    api.patch(f"/time/{e['id']}", body, 422)
    api.patch(f"/time/{e['id']}", {**body, "reason": "잘못 눌렀음"})
    log = detail(api, ref)["activity"][0]
    assert log["reason"] == "잘못 눌렀음" and log["before"]["category"] == "build" and log["after"]["category"] == "review"


# --- 7. 실험 끄기 ---

def test_disabling_simulation_freezes_it(api):
    ref = ext(api)
    start(api, ref)
    api.post("/time/start", {"run_id": ref["run_id"], "category": "build"})
    other = internal(api)
    api.patch("/settings", {"simulation_enabled": False})
    assert api.get("/session")["timer"] is None
    rid = ref["run_id"]
    say_body = {"body": "양식은요?", "client_key": "message-9999"}
    api.post(f"/runs/{rid}/messages", say_body, 403)
    api.post(f"/runs/{rid}/advance", {"from_day": 0, "from_event": 0}, 403)
    api.post("/projects", {"title": "x", "kind": "simulation"}, 403)
    api.get("/scenarios", 403)
    assert detail(api, ref)["readonly"] and api.get("/inbox") == []
    api.post(f"/runs/{other['run_id']}/tasks", {"title": "계속"})
    api.patch("/settings", {"simulation_enabled": True})
    api.post(f"/runs/{rid}/messages", say_body, 403)  # 다시 켜도 직접 재개하기 전에는 멈춰 있다
    api.post(f"/runs/{rid}/hold", {"kind": "paused", "on": False})
    api.post(f"/runs/{rid}/messages", say_body)


def test_live_is_closed(api):
    api.post("/projects", {"title": "실제", "kind": "live"}, 403)


# --- 9. 백업, 보안, 일정 ---

def test_backup_roundtrip_with_preview(api):
    ref = ext(api)
    say(api, ref["run_id"], "양식이 궁금해요", 1)
    start(api, ref)
    api.patch(f"/runs/{ref['run_id']}", {"budget_krw": 100_000})
    spend(api, ref["run_id"], 2, 1)
    api.patch(f"/mcp/projects/{ref['project_id']}", {"business": "money"})
    assert api.get("/status")["database"]["backup_at"] is None
    doc, before = api.get("/backup"), detail(api, ref)
    assert api.get("/status")["database"]["backup_at"]
    assert not any(k.startswith("sim_") for k in doc["tables"])
    internal(api, "복원하면 사라질 것")
    assert next(t for t in api.post("/restore/preview", doc)["tables"] if t["name"] == "projects") == {"name": "projects", "current": 2, "incoming": 1}
    broken = {**doc, "tables": {**doc["tables"], "costs": [{"id": 1, "category": "없음", "basis": "actual", "incurred_on": "2027-01-01"}]}}
    api.post("/restore", broken, 422)
    assert len(api.get("/projects")) == 2  # 실패하면 그대로
    api.post("/restore/preview", {**doc, "version": 99}, 422)
    assert doc["tables"]["projects"][0]["share_business"] == "money"
    api.post("/restore", doc)
    assert api.get("/mcp")["projects"][0]["share_business"] == "off"  # 복원한 파일만으로 공유를 시작하지 않는다
    after = detail(api, ref)
    for k in ("run", "messages", "requirements", "times", "baselines"):
        assert after[k] == before[k]
    advance(api, ref)  # 비공개 사건은 시나리오에서 다시 만들어진다
    assert len(detail(api, ref)["changes"]) == 1
    api.post(f"/runs/{ref['run_id']}/artifacts", {"name": "r.csv", "kind": "csv", "content": answers()})
    assert api.post(f"/runs/{ref['run_id']}/evaluate")["discovery"]["found"] == 1
    internal(api, "새 번호도 겹치지 않는다")


def test_other_sites_cannot_call(api):
    assert api.c.get("/api/session", headers={"host": "evil.example"}).status_code == 403
    assert api.c.post("/api/time/stop", json={}, headers={"origin": "https://evil.example"}).status_code == 403
    assert api.c.post("/api/time/stop", content="{}", headers={"content-type": "text/plain"}).status_code == 403


def test_api_needs_the_link_printed_in_terminal(api):
    c = TestClient(create_app(api.studio, "secret"), base_url="http://127.0.0.1:8787")
    body = {"workspace": "studio-test", "project": "x", "key": "x", "revision": 1, "approve": True}
    assert c.post("/api/proposals/decision", json=body).status_code == 401
    assert c.get("/api/backup").status_code == 401
    c.get("/open?key=wrong", follow_redirects=False)
    assert c.get("/api/session").status_code == 401
    assert c.get("/open?key=secret", follow_redirects=False).status_code == 303
    assert c.get("/api/session").status_code == 200
    cookie = c.cookies.jar.__iter__().__next__()
    assert cookie.has_nonstandard_attr("HttpOnly")


def test_resolved_failure_leaves_home(api):
    ref = internal(api)
    t = check(api, ref["run_id"], result="fail")
    assert [f["title"] for f in api.get("/home")["failures"]] == ["확인"]
    api.post(f"/tests/{t}/results", {"result": "pass", "evidence": "로그", "reviewer": "나"})
    assert api.get("/home")["failures"] == []


def test_agents_cannot_read_studio(urls, api):
    ext(api)
    with psycopg.connect(urls[1], autocommit=True) as conn:
        for (table,) in psycopg.connect(urls[0]).execute("SELECT tablename FROM pg_tables WHERE schemaname = 'studio'").fetchall():
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(f"SELECT * FROM studio.{table}")
    with psycopg.connect(urls[0]) as conn:  # 실수로 권한을 줘도 행은 보이지 않는다
        conn.execute("GRANT USAGE ON SCHEMA studio TO thinklayer_agent; GRANT SELECT ON ALL TABLES IN SCHEMA studio TO thinklayer_agent")
        conn.execute("SET ROLE thinklayer_agent")
        for (table,) in conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'studio'").fetchall():
            assert conn.execute(f"SELECT count(*) FROM studio.{table}").fetchone()[0] == 0
        conn.rollback()


def test_project_can_be_renamed_and_deleted_with_its_records(api):
    a, b = internal(api, "지울 것"), internal(api, "남길 것")
    path = f"/projects/{a['project_id']}"
    api.patch(path, {"title": "새 이름", "goal": "새 목표"})
    assert (detail(api, a)["run"]["project_title"], detail(api, a)["run"]["goal"]) == ("새 이름", "새 목표")
    api.patch(path, {"goal": None})
    assert detail(api, a)["run"]["goal"] == ""
    for bad in ({"title": "  "}, {"title": None}, {"kind": "live"}):
        api.patch(path, bad, 422)
    api.post(f"/runs/{a['run_id']}/tasks", {"title": "작업"})
    spend(api, a["run_id"], 1, 1)
    spend(api, b["run_id"], 1, 2)
    assert api.get(f"{path}/contents") == {"runs": 1, "tasks": 1, "times": 1, "costs": 0, "artifacts": 0}
    api.post("/time/start", {"run_id": a["run_id"], "category": "build"})
    api("DELETE", path, {}, 409)
    api.post("/time/stop")
    assert api("DELETE", path, {})["times"] == 2
    api.get(path, 404)
    api("DELETE", path, {}, 404)
    api.patch(path, {"title": "x"}, 404)
    assert [r["project_title"] for r in api.get("/projects")] == ["남길 것"]
    with psycopg.connect(api.owner) as conn:
        assert conn.execute("SELECT count(*) FROM studio.time_entries").fetchone()[0] == 1
        assert conn.execute("SELECT title, before->>'times' FROM studio.audit_log WHERE entity = 'project' AND action = 'delete'").fetchone() == ("새 이름", "2")
        other = conn.execute("INSERT INTO public.workspaces (key, name, kind) VALUES ('other-studio', 'x', 'internal') ON CONFLICT (key) DO UPDATE SET name = 'x' RETURNING id").fetchone()[0]
        foreign = conn.execute("INSERT INTO studio.projects (workspace_id, title, kind) VALUES (%s, '다른 공간', 'internal') RETURNING id", [other]).fetchone()[0]
    api("DELETE", f"/projects/{foreign}", {}, 404)
    api.post("/demo")
    demo = api.get("/projects?show=demo")[0]["project_id"]
    api("DELETE", f"/projects/{demo}", {}, 403)
    api.patch(f"/projects/{demo}", {"title": "x"}, 403)


def test_records_cannot_link_across_runs(api):
    a, b = internal(api, "가"), internal(api, "나")
    req = api.post(f"/runs/{a['run_id']}/requirements", {"title": "가의 것"})
    api.post(f"/runs/{b['run_id']}/tasks", {"title": "x", "requirement_id": req["id"]}, 404)


def test_thinklayer_proposal_in_inbox_and_reason_reaches_agent(api):
    human = Store(api.owner, "studio-test", "owner", "human")
    if not any(p["key"] == "docent" for p in human.list_projects()):
        human.add_project("docent", "AI Docent", "product")
    agent = Store(api.owner, "studio-test", "claude")
    agent.propose_item("docent", "decision", "login", "패스키", "패스키로 로그인한다", "더 안전하다")
    item = api.get("/inbox")[0]
    assert item["type"] == "proposal" and item["title"] == "패스키"
    body = {"workspace": "studio-test", "project": "docent", "key": "login", "revision": 1, "approve": False}
    api.post("/proposals/decision", body, 422)
    api.post("/proposals/decision", {**body, "reason": "복구 방법이 없다"})
    assert api.get("/inbox") == []
    assert agent.get_context("docent")["rejected"][0]["reason"] == "복구 방법이 없다"


def test_calendar_subtracts_blocks_and_flags_overload(api):
    today = datetime.now(SEOUL).date()
    blocks = [{"dow": d, "start_min": 540, "end_min": 1380, "kind": "available"} for d in range(7)]
    blocks += [{"dow": d, "start_min": 540, "end_min": 1080, "kind": "work"} for d in range(7)] + [{"dow": 0, "start_min": 1020, "end_min": 1140, "kind": "exercise"}]
    api("PUT", "/availability", {"blocks": blocks})
    monday = today - timedelta(days=today.weekday())
    c = api.get(f"/calendar?week={monday}")
    assert [d["hours"] for d in c["days"]] == [4, 5, 5, 5, 5, 5, 5] and not c["overload"]
    api.post(f"/runs/{internal(api)['run_id']}/tasks", {"title": "큰 일", "est_hours": 80, "due_date": str(today)})
    assert api.get(f"/calendar?week={monday}")["overload"]


def test_pure_calculations():
    assert subtract([(0, 100), (50, 200)], [(20, 30), (190, 300)]) == [(0, 20), (30, 190)]
    week = Week([{"dow": 0, "on_date": None, "start_min": 540, "end_min": 1080, "kind": "work"}])
    monday = datetime(2027, 1, 4, 17, 50, tzinfo=SEOUL)
    assert week.work_overlap(monday, 30) == 10 and not week.is_work(monday + timedelta(minutes=10))
    assert to_csv([{"a": "=1+1", "b": -5, "c": " @x"}], ["a", "b", "c"]).splitlines()[1] == "'=1+1,-5,' @x"


def test_internal_change_moves_deadline_and_common_cost_counts(api):
    ref = internal(api, duration_days=10)
    rid = ref["run_id"]
    api.post(f"/runs/{rid}/status", {"to": "develop"})
    before = datetime.fromisoformat(detail(api, ref)["run"]["due_at"])
    c = api.post(f"/runs/{rid}/changes", {"title": "기한 연장", "delta_days": 3})
    api.post(f"/changes/{c['id']}/decision", {"decision": "agree", "revision": 1})
    assert datetime.fromisoformat(detail(api, ref)["run"]["due_at"]) - before == timedelta(days=3)
    api.post("/costs", {"category": "subscription", "basis": "actual", "amount_krw": 30_000, "incurred_on": str(datetime.now(SEOUL).date())})
    assert api.get("/home?period=month")["cost_actual"] == 30_000 and detail(api, ref)["metrics"]["cost_count"] == 0


def test_script_type_does_not_depend_on_os_registry(tmp_path):
    code = ("import mimetypes; mimetypes.add_type('text/plain', '.js'); import thinklayer.studio.web;"
            "assert mimetypes.guess_type('a.js')[0] == 'text/javascript'")
    subprocess.run([sys.executable, "-c", code], check=True)


def test_home_lists_only_tasks_that_need_attention(api):
    ref = internal(api)
    today = datetime.now(SEOUL).date()
    for title, due in (("지난 일", today - timedelta(days=1)), ("오늘 일", today), ("나중 일", today + timedelta(days=3)), ("기한 없음", None)):
        api.post(f"/runs/{ref['run_id']}/tasks", {"title": title, "due_date": due and due.isoformat()})
    assert [t["title"] for t in api.get("/home")["tasks"]] == ["지난 일", "오늘 일"]


def fixed(**kw):
    return {"name": "가상 구독", "vendor": "가상 회사", "category": "subscription", "amount_krw": 20_000, "pay_day": 1, "start_month": "2026-01-01", **kw}


def test_fixed_costs_post_once_a_month(api):
    today = datetime.now(SEOUL).date()
    month, months = f"{today:%Y-%m}", (today.year - 2026) * 12 + today.month
    row = api.post("/fixed-costs", fixed(pay_day=31))
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda _: api.get("/home"), range(4)))
    with api.studio.tx() as cur:
        due = [r["incurred_on"] for r in cur.execute("SELECT incurred_on FROM studio.costs ORDER BY incurred_on").fetchall()]
    assert due[:2] == [date(2026, 1, 31), date(2026, 2, 28)] and len(due) in (months - 1, months)
    assert api("DELETE", f"/fixed-costs/{row['id']}", {})["costs"] == len(due)
    assert api.get(f"/costs?month={month}")["entries"] == []

    # 금액을 바꾸면 이번 달부터다. 지난달과 직접 고친 기록은 그대로 둔다
    row = api.post("/fixed-costs", fixed(varies=True))
    past = api.get("/costs?month=2026-03")["entries"][0]
    assert (past["amount_krw"], past["basis"], past["incurred_on"]) == (20_000, "estimate", "2026-03-01")
    assert api.get("/home")["month_cost"] == 20_000
    url = f"/fixed-costs/{row['id']}"
    api("PUT", url, fixed(varies=True, amount_krw=30_000))
    assert api.get("/costs?month=2026-03")["entries"][0]["amount_krw"] == 20_000
    now = api.get(f"/costs?month={month}")["entries"][0]
    assert now["amount_krw"] == 30_000
    api.patch(f"/costs/{now['id']}", {"amount_krw": 31_234, "basis": "actual", "receipt": "foreign", "vat_krw": 0})
    api("PUT", url, fixed(varies=True, amount_krw=40_000))
    assert api.get(f"/costs?month={month}")["entries"][0]["amount_krw"] == 31_234

    # 해지하면 마지막 달까지만 남는다
    api("PUT", url, fixed(varies=True, amount_krw=40_000, end_month="2026-03-01"))
    assert api.get("/costs?month=2026-04")["entries"] == [] and len(api.get("/costs?month=2026-03")["entries"]) == 1
    api("PUT", url, fixed(start_month="2026-02-01"), 422)
    api.post("/fixed-costs", fixed(pay_day=32), 422)
    api.post("/fixed-costs", fixed(vat_krw=20_001), 422)


def test_cost_ledger_csv_and_old_backup(api):
    ref = internal(api)
    api.post(f"/runs/{ref['run_id']}/costs", {"category": "metered", "basis": "actual", "amount_krw": None, "incurred_on": "2026-05-02", "note": "=1+1"})
    common = api.post("/costs", {"category": "other", "basis": "actual", "amount_krw": 11_000, "vat_krw": 1_000, "receipt": "card", "vendor": "가상 상점", "incurred_on": "2026-05-03", "note": "책상"})
    assert api.patch(f"/costs/{common['id']}", {"note": "의자"})["note"] == "의자"
    api.post("/fixed-costs", fixed(start_month="2026-06-01", end_month="2026-06-01"))
    rows = list(csv.DictReader(io.StringIO(api.get("/costs.csv?year=2026").lstrip("\ufeff"))))
    assert [(r["내용"], r["프로젝트"], r["금액(원)"], r["그중 부가세(원)"], r["증빙"], r["고정비"]) for r in rows] == [
        ("'=1+1", "내부 도구", "미확인", "미확인", "미확인", ""), ("의자", "공통", "11000", "1000", "카드 전표", ""), ("가상 구독", "공통", "20000", "미확인", "미확인", "예")]
    doc = api.get("/backup")
    api.post("/restore", doc)
    assert api.get("/costs?month=2026-06")["year_total"] == 31_000
    del doc["tables"]["fixed_costs"]
    doc["tables"]["costs"] = [{k: v for k, v in c.items() if k not in ("vendor", "receipt", "vat_krw", "fixed_id", "month")} for c in doc["tables"]["costs"]]
    api.post("/restore", doc)
    assert api.get("/costs?month=2026-06")["fixed"] == []


def test_fixed_cost_edits_keep_what_the_owner_wrote(api):
    today = datetime.now(SEOUL).date()
    month = f"{today:%Y-%m}"
    url = f"/fixed-costs/{api.post('/fixed-costs', fixed())['id']}"
    row = api.get(f"/costs?month={month}")["entries"][0]
    api.patch(f"/costs/{row['id']}", {"category": "infra"})
    api("PUT", url, fixed(amount_krw=30_000))
    api("PUT", url, fixed(amount_krw=30_000, end_month="2026-03-01"))
    kept = api.get(f"/costs?month={month}")["entries"]
    assert [(c["category"], c["amount_krw"]) for c in kept] == [("infra", 20_000)]
    assert api.get("/costs?month=2026-04")["entries"] == []

    # 결제일을 옮기면 이번 달 기록도 옮긴다. 아직 오지 않은 날이면 그날까지 기록하지 않는다
    moved = api.post("/fixed-costs", fixed(name="옮길 구독", start_month=f"{month}-01"))
    api("PUT", f"/fixed-costs/{moved['id']}", fixed(name="옮길 구독", start_month=f"{month}-01", pay_day=31))
    last = (today.replace(day=1) + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    rows = [c["incurred_on"] for c in api.get(f"/costs?month={month}")["entries"] if c["fixed_id"] == moved["id"]]
    assert rows == ([str(last)] if today == last else [])


def test_costs_stay_in_their_workspace(api):
    mine = api.post("/fixed-costs", fixed())
    desk = api.post("/costs", {"category": "other", "basis": "actual", "amount_krw": 11_000, "incurred_on": "2026-05-03", "note": "책상"})
    before = api.get("/costs?month=2026-05")
    other = Studio(api.owner, "studio-other", "owner")
    other.ensure_workspace()
    spy = Api(TestClient(create_app(other, "k"), base_url="http://127.0.0.1:8787", cookies={"studio_8787": "k"}))
    seen = spy.get("/costs?month=2026-05")
    assert (seen["entries"], seen["fixed"], seen["year_total"]) == ([], [], 0)
    assert spy.get("/home")["month_cost"] in (0, None)
    spy("PUT", f"/fixed-costs/{mine['id']}", fixed(), 404)
    spy("DELETE", f"/fixed-costs/{mine['id']}", {}, 404)
    spy.patch(f"/costs/{desk['id']}", {"note": "x"}, 404)
    assert api.get("/costs?month=2026-05") == before
    spy.get("/backup", 409)
    spy.post("/restore", api.get("/backup"), 409)
    assert api.get("/costs?month=2026-05") == before


def test_cost_workspace_migration_keeps_existing_costs(urls):
    """0007까지 쓰던 DB에 0008을 적용해도 비용이 남고 Studio의 작업 공간에 붙는다."""
    from importlib.resources import files
    sql = files("thinklayer").joinpath("migrations/0008_cost_workspace.sql").read_text("utf-8")
    with psycopg.connect(urls[0]) as conn:
        conn.execute("TRUNCATE studio.projects, studio.fixed_costs, studio.costs CASCADE")
        conn.execute("ALTER TABLE studio.costs DROP COLUMN workspace_id")
        conn.execute("ALTER TABLE studio.fixed_costs DROP COLUMN workspace_id")
        ws = [conn.execute("INSERT INTO public.workspaces (key, name, kind) VALUES (%s, 'x', 'internal') ON CONFLICT (key) DO UPDATE SET name = 'x' RETURNING id", [k]).fetchone()[0]
              for k in ("mig-a", "mig-b")]
        conn.execute("INSERT INTO studio.projects (workspace_id, title, kind) VALUES (%s, '가상', 'internal')", [ws[1]])
        conn.execute("INSERT INTO studio.fixed_costs (name, category, amount_krw, pay_day, start_month) VALUES ('구독', 'subscription', 1, 1, '2026-01-01')")
        conn.execute("INSERT INTO studio.costs (category, basis, amount_krw, incurred_on) VALUES ('other', 'actual', 5, '2026-01-02')")
        conn.execute(sql)
        for table in ("fixed_costs", "costs"):
            assert conn.execute(f"SELECT workspace_id FROM studio.{table}").fetchall() == [(ws[1],)]
            conn.execute(f"ALTER TABLE studio.{table} DROP COLUMN workspace_id")
        conn.execute("DROP TABLE studio_home")
        conn.execute("INSERT INTO studio.projects (workspace_id, title, kind) VALUES (%s, '가상', 'internal')", [ws[0]])
        with pytest.raises(psycopg.errors.RaiseException, match="주인을 알 수 없습니다"):
            conn.execute(sql)
        conn.rollback()
