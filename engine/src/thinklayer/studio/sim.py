"""가상 고객. 일반 프로젝트 경로에서는 이 모듈을 불러오지 않는다."""

from psycopg.types.json import Jsonb

from ..store import StoreError
from . import ext001

SCENARIOS = {"EXT-001": ext001}


def public() -> list[dict]:
    return [s.PUBLIC for s in SCENARIOS.values()]


def scenario(run: dict):
    return SCENARIOS[run["scenario_key"]]


def say(cur, run: dict, body: str, author: str = "customer", day: int | None = None) -> int:
    return cur.execute(
        "INSERT INTO studio.messages (run_id, author, body, virtual_day) VALUES (%s, %s, %s, %s) RETURNING id",
        [run["id"], author, body, run["virtual_day"] if day is None else day]).fetchone()["id"]


def _later(cur, run: dict, kind: str, ref: int, payload: dict) -> None:
    cur.execute("INSERT INTO studio.sim_events (run_id, key, day, payload) VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING",
                [run["id"], f"{kind}:{ref}", run["virtual_day"] + 1, Jsonb({"kind": kind, **payload})])


def _reveal(cur, run: dict, topic: str) -> None:
    if topic in scenario(run).TOPICS:
        cur.execute("INSERT INTO studio.sim_reveals VALUES (%s, %s) ON CONFLICT DO NOTHING", [run["id"], topic])


def reply(cur, run: dict, message_id: int, text: str) -> None:
    s = scenario(run)
    topic = s.classify(text)
    if run["persona"] == "slow":
        _later(cur, run, "reply", message_id, {"topic": topic})
        return
    _answer(cur, run, topic)


def _answer(cur, run: dict, topic: str | None, day: int | None = None) -> None:
    s = scenario(run)
    say(cur, run, s.UNCLEAR if topic is None else s.MIXED if topic == "mixed" else s.TOPICS[topic][1], day=day)
    if topic:
        _reveal(cur, run, topic)


def schedule(cur, run: dict) -> None:
    """착수일을 기준으로 정해진 사건을 등록한다. 백업 복원 뒤에도 다시 부를 수 있다."""
    s = scenario(run)
    for key, day in (("change", run["start_vday"] + s.CHANGE["day"]), ("deadline", run["due_vday"])):
        cur.execute("INSERT INTO studio.sim_events (run_id, key, day, payload) VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING",
                    [run["id"], key, day, Jsonb({"kind": key})])


def change_answer(cur, run: dict, change: dict) -> str:
    """합의 요청에 대한 고객 반응: yes, no, later."""
    s = scenario(run)
    if run["persona"] == "slow":
        _later(cur, run, "change_reply", change["id"] * 1000 + change["revision"], {"change_id": change["id"]})
        return "later"
    ok = change["delta_krw"] <= s.CHANGE_LIMIT_KRW
    say(cur, run, s.CHANGE_YES if ok else s.CHANGE_NO)
    return "yes" if ok else "no"


def next_event(cur, run: dict) -> dict:
    row = cur.execute("SELECT * FROM studio.sim_events WHERE run_id = %s AND fired_at IS NULL "
                      "ORDER BY day, id LIMIT 1 FOR UPDATE", [run["id"]]).fetchone()
    if not row:
        raise StoreError("NOT_FOUND", "남은 사건이 없습니다. 착수 전이라면 먼저 고객에게 질문하세요.")
    return row


def fire(cur, run: dict, event: dict, agree) -> None:
    """사건을 한 번 실행한다. agree(change)는 합의를 반영하는 공통 함수다."""
    s, kind, day = scenario(run), event["payload"]["kind"], max(event["day"], run["virtual_day"])
    if kind == "reply":
        _answer(cur, run, event["payload"]["topic"], day)
    elif kind == "change":
        c = s.CHANGE
        msg = say(cur, run, c["message"], day=day)
        cur.execute(
            "INSERT INTO studio.changes (run_id, event_key, source_message_id, title, body, delta_krw, delta_hours, "
            "delta_days, expires_vday) VALUES (%s, 'change', %s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
            [run["id"], msg, c["title"], c["message"], c["delta_krw"], c["delta_hours"], c["delta_days"],
             day + c["valid_days"]])
    elif kind == "deadline":
        if run["delivered_at"] is None:
            say(cur, run, s.DEADLINE, day=day)
    elif kind == "change_reply":
        change = cur.execute("SELECT * FROM studio.changes WHERE id = %s AND status = 'quoted' FOR UPDATE",
                             [event["payload"]["change_id"]]).fetchone()
        if change:
            ok = change["delta_krw"] <= s.CHANGE_LIMIT_KRW
            say(cur, run, s.CHANGE_YES if ok else s.CHANGE_NO, day=day)
            if ok:
                agree(change)
    cur.execute("UPDATE studio.sim_events SET fired_at = now() WHERE id = %s", [event["id"]])


def discovery(cur, run: dict) -> dict:
    s = scenario(run)
    need = {k for k, t in s.TOPICS.items() if t[2]}
    got = {r["topic"] for r in cur.execute("SELECT topic FROM studio.sim_reveals WHERE run_id = %s", [run["id"]])}
    return {"found": len(need & got), "total": len(need)}


def rebuild(cur, run: dict) -> None:
    """백업에는 비공개 자료가 없다. 공개된 대화에서 알아낸 주제를 되살리고 남은 사건을 다시 등록한다."""
    s = scenario(run)
    bodies = {r["body"] for r in cur.execute("SELECT body FROM studio.messages WHERE run_id = %s AND author = 'customer'",
                                             [run["id"]])}
    for topic, (_, answer, _) in s.TOPICS.items():
        if answer in bodies:
            _reveal(cur, run, topic)
    if run["start_vday"] is not None:
        schedule(cur, run)
        cur.execute("UPDATE studio.sim_events SET fired_at = now() WHERE run_id = %s AND day <= %s AND key IN ('change', 'deadline')",
                    [run["id"], run["virtual_day"]])
