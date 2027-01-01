import secrets
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import psycopg
import pytest

from thinklayer import db
from thinklayer.redact import redact
from thinklayer.store import Store, StoreError


def code(fn, *args, **kwargs):
    with pytest.raises(StoreError) as e:
        fn(*args, **kwargs)
    return e.value.code


def propose(store, content="A", **kw):
    return store.propose_item("docent", "decision", "engine", "엔진 선택", content, rationale="비교 결과", **kw)


def test_migrate_is_idempotent(urls):
    assert db.migrate(urls[0]) == []


def test_confirmed_value_survives_agent_proposal(ws):
    human, agent = ws
    assert propose(agent)["revision"] == 1
    assert agent.get_context("docent")["confirmed"] == []
    human.decide_item("docent", "engine", 1, True)
    propose(agent, "B")
    ctx = agent.get_context("docent")
    assert [i["content"] for i in ctx["confirmed"]] == ["A"]
    assert [i["content"] for i in ctx["pending"]] == ["B"]
    human.decide_item("docent", "engine", 2, True, "더 낫다")
    assert [i["content"] for i in agent.get_context("docent")["confirmed"]] == ["B"]
    assert [h["content"] for h in agent.item_history("docent", "engine")] == ["A", "B"]


def test_decision_rules(ws):
    human, agent = ws
    assert code(agent.propose_item, "docent", "decision", "x", "t", "c") == "INVALID"
    propose(agent)
    propose(agent, "B")
    assert code(propose, agent, "C", expected_revision=1) == "CONFLICT"
    human.decide_item("docent", "engine", 2, True)
    assert code(human.decide_item, "docent", "engine", 1, True) == "CONFLICT"
    assert code(human.decide_item, "docent", "engine", 2, False) == "CONFLICT"
    assert code(human.decide_item, "docent", "engine", 9, True) == "NOT_FOUND"


def test_retire_needs_approval(ws):
    human, agent = ws
    propose(agent)
    human.decide_item("docent", "engine", 1, True)
    propose(agent, "더는 필요 없음", retire=True)
    assert len(agent.get_context("docent")["confirmed"]) == 1
    human.decide_item("docent", "engine", 2, True)
    assert agent.get_context("docent")["confirmed"] == []


def test_agent_cannot_approve_even_when_code_is_bypassed(ws, urls):
    _, agent = ws
    propose(agent)
    assert code(agent.decide_item, "docent", "engine", 1, True) == "FORBIDDEN"
    # actor_kind를 속여도 DB 권한에서 막힌다.
    assert code(replace(agent, actor_kind="human").decide_item, "docent", "engine", 1, True) == "FORBIDDEN"
    assert code(replace(agent, actor_kind="human").start_run, "docent", "g") == "FORBIDDEN"


@pytest.mark.parametrize("statement", [
    "UPDATE items SET confirmed_revision = 1",
    "INSERT INTO approvals (workspace_id, item_id, revision, decision, decided_by) SELECT workspace_id, id, 1, 'approved', 'me' FROM items",
    "UPDATE events SET title = 'x'",
    "DELETE FROM events",
    "DELETE FROM item_revisions",
    "UPDATE item_revisions SET content = 'x'",
    "INSERT INTO workspaces (key, name, kind) VALUES ('x', 'x', 'internal')",
    "TRUNCATE runs",
])
def test_agent_role_has_no_dangerous_privileges(urls, statement):
    with psycopg.connect(urls[1]) as conn, pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute(statement)


def test_client_isolation(ws, urls):
    human, agent = ws
    key = f"client-{secrets.token_hex(4)}"
    client_human = Store(urls[0], key, "owner", "human")
    client_human.add_workspace("고객", "client")
    client_human.add_project("site", "고객 사이트", "client")
    client_agent = Store(urls[1], key, "codex")
    secret = client_agent.record_event("site", "failure", "고객비밀오류", reproduce="false")["id"]
    client_agent.propose_item("site", "requirement", "tone", "말투", "고객비밀말투")

    assert agent.search("고객비밀") == []
    assert human.search("고객비밀") == []
    assert {r["type"] for r in client_agent.search("고객비밀")} == {"event", "item"}
    assert code(agent.get_context, "site") == "NOT_FOUND"
    assert code(agent.record_event, "docent", "fix", "f", failure_id=secret) == "NOT_FOUND"
    # WHERE 절을 빠뜨린 질의도 다른 고객의 행을 보지 못한다.
    with psycopg.connect(urls[1]) as conn:
        assert conn.execute("SELECT count(*) FROM events").fetchone()[0] == 0
        conn.execute("SELECT set_config('thinklayer.workspace', %s, false)", [agent.workspace])
        for table in ("events", "failures", "items", "item_revisions"):
            assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM workspaces").fetchone()[0] == 1


def test_project_kind_must_match_workspace(ws):
    assert code(ws[0].add_project, "c", "c", "client") == "INVALID"


def test_failure_needs_verified_fix(ws):
    _, agent = ws
    run = agent.start_run("docent", "검색 고치기", task_ref="task_1")["id"]
    fail = agent.record_event("docent", "failure", "검색 실패", run_id=run, reproduce="false")["id"]

    def state():
        return agent.get_failure("docent", fail)["state"]

    assert state() == "open"
    agent.record_event("docent", "fix", "색인 수정", run_id=run, failure_id=fail)
    assert state() == "fix_unverified"
    agent.record_event("docent", "verification", "재시험", run_id=run, failure_id=fail, outcome="failed")
    assert state() == "open"
    agent.record_event("docent", "verification", "다른 시험", run_id=run, outcome="passed")
    assert code(agent.finish_run, "docent", run, "succeeded", "끝") == "INCOMPLETE"
    agent.record_event("docent", "fix", "다시 수정", run_id=run, failure_id=fail)
    agent.record_event("docent", "verification", "재시험", run_id=run, failure_id=fail, outcome="passed")
    assert state() == "resolved"
    assert agent.finish_run("docent", run, "succeeded", "끝")["status"] == "succeeded"
    assert agent.get_context("docent")["resolved_failures"][0]["fix_title"] == "다시 수정"


def test_run_completion_rules(ws):
    _, agent = ws
    run = agent.start_run("docent", "g")["id"]
    assert code(agent.finish_run, "docent", run, "succeeded", "끝") == "INCOMPLETE"
    assert code(agent.finish_run, "docent", run, "handed_off", "한도") == "INVALID"
    assert code(agent.finish_run, "atlas", run, "unverified", "끝") == "NOT_FOUND"
    agent.finish_run("docent", run, "handed_off", "한도 도달", "테스트부터 재개")
    assert code(agent.finish_run, "docent", run, "unverified", "끝") == "CONFLICT"
    assert code(agent.record_event, "docent", "note", "늦은 기록", run_id=run) == "CONFLICT"


def test_handoff_between_agents(ws):
    human, claude = ws
    codex = replace(claude, actor="codex")
    propose(claude)
    human.decide_item("docent", "engine", 1, True)
    first = claude.start_run("docent", "검색 구현", task_ref="task_7")["id"]
    claude.record_event("docent", "failure", "한국어 검색 0건", "조사 처리 누락", run_id=first, reproduce="pytest -k ko")
    claude.finish_run("docent", first, "handed_off", "색인까지 완료", "조사 처리부터")
    claude.start_run("docent", "무관한 작업", task_ref="task_8")

    ctx = codex.get_context("docent", "task_7")
    assert [(r["id"], r["next_step"], r["actor"]) for r in ctx["runs"]] == [(first, "조사 처리부터", "claude")]
    assert ctx["confirmed"][0]["rationale"] == "비교 결과"
    assert ctx["unresolved_failures"][0]["reproduce"] == "pytest -k ko"
    codex.start_run("docent", "이어서 구현", task_ref="task_7", continues_run_id=first)
    assert codex.get_context("docent", "task_7")["runs"][0]["continues_run_id"] == first


def test_cross_review_by_another_agent(ws, urls):
    human, claude = ws
    codex = replace(claude, actor="codex")
    first = claude.start_run("docent", "검색 구현", task_ref="t")["id"]
    mine = codex.start_run("docent", "검색 교차 검증")["id"]

    def check(store, run, target, outcome="passed", **kw):
        return store.record_event("docent", kw.pop("kind", "verification"), "직접 실행해 확인", run_id=run, outcome=outcome,
                                  data={"reviews_run_id": target}, **{"reproduce": "pytest -q", **kw})

    def waiting(store):
        return [r["id"] for r in store.get_context("docent")["to_review"]]

    assert code(check, codex, mine, first) == "CONFLICT"  # 아직 진행 중
    claude.finish_run("docent", first, "unverified", "구현 완료")
    assert waiting(codex) == [first] and waiting(claude) == []
    assert code(check, codex, mine, first, reproduce=" ") == "INVALID"
    assert code(check, codex, None, first) == "INVALID"
    assert code(check, codex, mine, str(first)) == "INVALID"
    assert code(check, codex, mine, True) == "INVALID"
    assert code(check, codex, mine, 10**9) == "NOT_FOUND"
    assert code(check, codex, mine, first, None, kind="note") == "INVALID"
    own = claude.start_run("docent", "내 작업 확인")["id"]
    assert code(check, claude, own, first) == "INVALID"  # 자기 작업

    # 규칙을 거치지 않고 넣은 자기 검증도 교차 검증으로 치지 않는다
    with psycopg.connect(urls[0]) as conn:
        conn.execute("INSERT INTO events (workspace_id, project_id, run_id, kind, title, outcome, data, actor_kind, actor) "
                     "SELECT workspace_id, project_id, id, 'verification', 'x', 'passed', jsonb_build_object('reviews_run_id', id), 'agent', 'claude' "
                     "FROM runs WHERE id = %s", [first])

    def review():
        return next((r["review"], r["reviewed_by"]) for r in claude.get_context("docent")["runs"] if r["id"] == first)

    assert review() == (None, None)
    assert "failure" in check(codex, mine, first, "failed")["next"]
    assert review() == ("failed", "codex")
    assert "next" not in check(codex, mine, first)
    assert review() == ("passed", "codex") and waiting(codex) == []
    codex.finish_run("docent", mine, "succeeded", "확인함")
    assert waiting(claude) == []  # 확인만 한 실행을 다시 확인하지 않는다


def test_review_is_not_evidence_for_own_work(ws):
    _, claude = ws
    codex = replace(claude, actor="codex")
    done = claude.start_run("docent", "구현")["id"]
    claude.finish_run("docent", done, "unverified", "끝")
    other = claude.start_run("docent", "무관한 작업")["id"]

    def review(run):
        return codex.record_event("docent", "verification", "확인", run_id=run, outcome="passed", reproduce="pytest", data={"reviews_run_id": done})

    assert code(review, other) == "INVALID"  # 남의 실행에 붙이면 그 작업의 성공 근거가 된다
    assert code(claude.finish_run, "docent", other, "succeeded", "끝") == "INCOMPLETE"
    both = codex.start_run("docent", "구현하며 확인")["id"]
    codex.record_event("docent", "change", "검색 수정", run_id=both)
    review(both)
    assert code(codex.finish_run, "docent", both, "succeeded", "끝") == "INCOMPLETE"
    codex.record_event("docent", "verification", "내 시험", run_id=both, outcome="passed")
    review(both)
    codex.finish_run("docent", both, "succeeded", "끝")
    assert [r["id"] for r in claude.get_context("docent")["to_review"]] == [both]

    only = codex.start_run("docent", "확인만")["id"]
    codex.record_event("docent", "verification", "시험 통과", run_id=only, outcome="passed")
    codex.record_event("docent", "verification", "문제 있음", run_id=only, outcome="failed", reproduce="pytest", data={"reviews_run_id": done})
    assert code(codex.finish_run, "docent", only, "succeeded", "끝") == "INCOMPLETE"


def test_only_the_last_run_of_a_chain_waits_for_review(ws):
    human, claude = ws
    first = claude.start_run("docent", "구현")["id"]
    claude.finish_run("docent", first, "unverified", "절반")
    last = claude.start_run("docent", "마무리", continues_run_id=first)["id"]
    claude.finish_run("docent", last, "unverified", "끝")
    assert [r["id"] for r in human.get_context("docent")["to_review"]] == [last]


def test_idempotency(ws):
    _, agent = ws
    a = agent.record_event("docent", "note", "한 번", data={"n": 1}, idempotency_key="k")
    b = agent.record_event("docent", "note", "한 번", data={"n": 1}, idempotency_key="k")
    assert a["id"] == b["id"] and b["duplicate"]
    assert code(agent.record_event, "docent", "note", "다름", idempotency_key="k") == "CONFLICT"


def test_concurrent_proposals_keep_every_revision(ws):
    _, agent = ws
    with ThreadPoolExecutor(8) as pool:
        revisions = list(pool.map(lambda n: propose(agent, str(n))["revision"], range(16)))
    assert sorted(revisions) == list(range(1, 17))


def test_search_across_projects_and_literal_wildcards(ws):
    _, agent = ws
    agent.record_event("docent", "failure", "버튼이 카드를 가림", "모바일 하단", reproduce="x")
    agent.record_event("atlas", "note", "100% 폭 버튼")
    assert {r["project"] for r in agent.search("버튼")} == {"docent", "atlas"}
    assert [r["state"] for r in agent.search("버튼 모바일")] == ["open"]
    assert [r["project"] for r in agent.search("100%")] == ["atlas"]
    assert agent.search("%", "docent") == []


def test_knowledge_gaps(ws):
    _, agent = ws
    agent.record_event("docent", "knowledge_gap", "코사인 유사도")
    assert [g["title"] for g in agent.knowledge_gaps()] == ["코사인 유사도"]


def test_secrets_are_redacted_before_saving(ws):
    _, agent = ws
    token = "ghp_" + "a1" * 18
    eid = agent.record_event("docent", "failure", "인증 실패", f"Authorization: Bearer {token}",
                             reproduce=f"curl https://u:{token}@x.dev", data={"log": [token]})["id"]
    row = agent.get_failure("docent", eid)
    assert token not in str(row)
    assert "보통 문장은 그대로" == redact("보통 문장은 그대로")


def test_failure_needs_a_way_to_reproduce(ws):
    for bad in (None, "", "  "):
        with pytest.raises(StoreError, match="reproduce"):
            ws[1].record_event("docent", "failure", "실패", reproduce=bad)


def test_repeated_failure_changes_method_then_hands_off(ws):
    human, claude = ws
    codex = replace(claude, actor="codex")
    first = claude.record_event("docent", "failure", "로그인 시험 시간 초과", reproduce="pytest  -k login")
    assert set(first) == {"id", "duplicate"}
    human.record_event("docent", "verification", "재현", failure_id=first["id"], outcome="failed")  # 사람의 확인은 세지 않는다
    claude.record_event("docent", "fix", "대기 시간을 늘림", failure_id=first["id"])
    second = claude.record_event("docent", "verification", "다시 시간 초과", failure_id=first["id"], outcome="failed")
    assert (second["times"], second["tried_by"]) == (2, {"claude": 2}) and "다른 방법" in second["next"]
    third = claude.record_event("docent", "failure", "또 멈춤", reproduce="PYTEST -k login")  # 제목이 달라도 명령이 같다
    assert "hand_off" not in second and third["hand_off"] is True
    assert third["times"] == 3 and "blocked" in third["next"] and "다른 에이전트" in third["next"]
    assert {f["times"] for f in claude.get_context("docent")["unresolved_failures"]} == {3}

    taken = codex.record_event("docent", "failure", "로그인 시험 시간 초과", reproduce="pytest -k login -x")  # 명령이 달라도 제목이 같다
    assert taken["tried_by"] == {"claude": 3, "codex": 1} and "다른 방법" in taken["next"]
    for _ in range(2):
        last = codex.record_event("docent", "verification", "실패", failure_id=taken["id"], outcome="failed")
    assert "사람이 정할 것" in last["next"]
    # 다른 프로젝트의 같은 이름은 섞이지 않고, 해결하면 처음부터 다시 센다
    assert "times" not in claude.record_event("atlas", "failure", "로그인 시험 시간 초과", reproduce="pytest -k login")
    for fid in (first["id"], third["id"], taken["id"]):
        claude.record_event("docent", "fix", "가짜 시계를 씀", "실제 시간을 기다리지 않음", failure_id=fid)
        claude.record_event("docent", "verification", "통과", failure_id=fid, outcome="passed")
    again = claude.record_event("docent", "failure", "로그인 시험 시간 초과", reproduce="pytest -k login")
    assert "times" not in again and again["past_fixes"][0]["fix_title"] == "가짜 시계를 씀"


def test_past_fixes_need_shared_words_and_stay_in_the_workspace(ws, urls):
    human, agent = ws
    fid = agent.record_event("atlas", "failure", "모바일 카드 버튼 가림", reproduce="a")["id"]
    agent.record_event("atlas", "fix", "여백 추가", failure_id=fid)
    agent.record_event("atlas", "verification", "통과", failure_id=fid, outcome="passed")
    assert agent.record_event("docent", "failure", "모바일 목록 버튼 가림", reproduce="b")["past_fixes"][0]["project"] == "atlas"
    assert "past_fixes" not in agent.record_event("docent", "failure", "모바일 로그인 오류", reproduce="c")
    other = f"{human.workspace}-x"
    boss = replace(human, workspace=other)
    boss.add_workspace("다른 고객", "client")
    boss.add_project("site", "x", "client")
    assert "past_fixes" not in replace(agent, workspace=other).record_event("site", "failure", "모바일 카드 버튼 가림", reproduce="a")
