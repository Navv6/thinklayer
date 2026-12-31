"""화면을 둘러보기 위한 예시. 모든 행에 데모 표시를 달고 실측 통계, 매출, 비교에서 뺀다."""

from datetime import UTC, datetime, timedelta

from psycopg.types.json import Jsonb

from .core import Studio
from .report import SEOUL


def clear(s: Studio) -> None:
    with s.tx() as cur:
        cur.execute("DELETE FROM studio.projects WHERE is_demo")
        cur.execute("DELETE FROM studio.time_entries WHERE is_demo")


def load(s: Studio) -> dict:
    clear(s)
    now = datetime.now(UTC)
    today = now.astimezone(SEOUL).replace(hour=0, minute=0, second=0, microsecond=0)

    def at(days: int, hour: float) -> datetime:
        return min(today - timedelta(days=days) + timedelta(hours=hour), now)

    with s.tx() as cur:
        ws = cur.execute("SELECT id FROM public.workspaces WHERE key = %s", [s.workspace]).fetchone()["id"]

        def add(table: str, **v) -> int:
            cols = ", ".join(v)
            return cur.execute(f"INSERT INTO studio.{table} ({cols}) VALUES ({', '.join(['%s'] * len(v))}) RETURNING id",
                               [Jsonb(x) if isinstance(x, dict) else x for x in v.values()]).fetchone()["id"]

        def project(title, kind, goal):
            return add("projects", workspace_id=ws, title=f"[데모] {title}", kind=kind, goal=goal, is_demo=True)

        def spend(run, rows):
            for days, hour, length, cat in rows:
                if at(days, hour) < at(days, hour + length):
                    add("time_entries", run_id=run, category=cat, started_at=at(days, hour), ended_at=at(days, hour + length), is_demo=True)

        def agent(run, rows, name="Claude Code"):
            for days, hour, length, result, note in rows:
                if at(days, hour) < at(days, hour + length):
                    add("sessions", run_id=run, agent=name, started_at=at(days, hour), ended_at=at(days, hour + length), result=result,
                        note=note, source="demo", checkpoint="시험 통과 지점 저장" if result != "done" else "")

        def test(run, title, results, req=None):
            t = add("tests", run_id=run, requirement_id=req, title=title, expected="요구사항과 같음")
            for i, (res, actual) in enumerate(results):
                add("test_results", test_id=t, result=res, actual=actual, evidence="데모 증거" if res == "pass" else "", reviewer="나",
                    created_at=at(2 - i, 21))

        sim = project("검사 성적서 자동화", "simulation", "가상 외주를 끝까지 진행하며 시간과 비용을 잰다")
        common = {"project_id": sim, "task_key": "demo-cert", "is_demo": True, "budget_krw": 200_000, "source": "데모"}
        first = add("runs", **common, label="실행 1", env="A", status="accepted", contract_krw=3_000_000, target_hours=25, cap_hours=30,
                    started_at=at(24, 20), due_at=at(10, 20), delivered_at=at(11, 21), accepted_at=at(10, 21), ended_at=at(10, 21),
                    conditions={"모델": "예시 모델"})
        spend(first, [(d, 19.5, 2.5, "build") for d in range(23, 13, -1)] + [(12, 19, 3, "review"), (11, 20, 1.5, "delivery")])
        run = add("runs", **common, label="실행 2", env="C", status="develop", contract_krw=3_000_000, target_hours=25, cap_hours=30,
                  started_at=at(7, 20), due_at=today + timedelta(days=6, hours=20), baseline_run_id=first, prior_exposure=True,
                  conditions={"모델": "예시 모델"})
        spend(run, [(7, 20, 1, "meeting"), (6, 19.5, 2, "build"), (5, 20, 1.5, "build"), (4, 19.5, 2.5, "build"), (3, 21, 1, "review"),
                    (2, 19.5, 2, "build"), (1, 20, 1.5, "rework"), (0, 7, 0.5, "review")])
        agent(run, [(6, 23, 3, "done", "양식 3종 채우기"), (4, 22.5, 4, "done", "PDF 저장"), (2, 23, 2.5, "handed_off", "경계값 판정"),
                    (1, 23, 4, "interrupted", "재발행 이력: 시험 1건 실패로 중단"), (0, 8, 1, "done", "실패 원인 수정")])
        reqs = [add("requirements", run_id=run, title=t, acceptance=a) for t, a in (
            ("공통 양식 3종 유지", "인쇄 결과가 기존과 같다"), ("경계값은 합격", "상하한과 같은 값이 합격"), ("재발행 이력 보존", "이전 기록과 개정번호가 남는다"))]
        test(run, "양식 3종 인쇄 비교", [("pass", "3종 모두 일치")], reqs[0])
        test(run, "경계값 판정", [("fail", "하한과 같은 값이 불합격으로 나옴"), ("pass", "20건 모두 일치")], reqs[1])
        test(run, "같은 LOT 재발행", [("fail", "개정번호가 올라가지 않음")], reqs[2])
        add("changes", run_id=run, title="월별 불량률 차트 추가", body="월별로 불량률을 볼 수 있으면 좋겠어요.", delta_krw=300_000, delta_hours=4)
        add("costs", run_id=run, category="metered", basis="actual", amount_krw=18_400, incurred_on=at(3, 12).date(), evidence="데모")
        add("costs", run_id=run, category="subscription", basis="estimate", amount_krw=22_000, incurred_on=at(1, 12).date(), note="구독료 배분 추정")
        add("costs", run_id=run, category="infra", basis="actual", amount_krw=None, incurred_on=at(1, 12).date(), note="청구 전")
        add("interventions", run_id=run, kind="question", happened_at=at(1, 12.2), minutes=6, note="판정 규칙 질문에 답함")
        add("tasks", run_id=run, title="재발행 개정번호 수정", status="blocked", blocked_reason="고객에게 개정번호 표기 확인 필요", est_hours=1.5,
            due_date=today.date() + timedelta(days=1))

        docent = add("runs", project_id=project("AI Docent 챗봇 개선", "internal", "답변마다 자료 출처를 보여준다"), task_key="demo-docent", is_demo=True,
                     label="실행 1", status="develop", target_hours=12, started_at=at(9, 20), source="데모")
        spend(docent, [(5, 21.5, 1, "build"), (3, 19.5, 1.2, "build"), (1, 21.6, 0.8, "review")])
        agent(docent, [(5, 23, 2, "done", "출처 표시"), (3, 22, 3, "done", "검색 정확도 시험")], "Codex")
        q = add("requirements", run_id=docent, title="답변에 자료 출처 표시", acceptance="모든 답변에 링크가 하나 이상 있다")
        test(docent, "출처 링크 확인", [("pass", "질문 20개 모두 표시")], q)
        test(docent, "휴대폰에서 링크 열기", [])
        add("tasks", run_id=docent, title="휴대폰 입력창 확인", est_hours=1, due_date=today.date() + timedelta(days=2))

        atlas = add("runs", project_id=project("Design Atlas 부품 정리", "internal", "하단 시트에 실제 데이터를 연결한다"), task_key="demo-atlas", is_demo=True,
                    label="실행 1", status="verify", target_hours=6, started_at=at(6, 20), source="데모")
        spend(atlas, [(6, 21.6, 1, "build"), (2, 21.6, 1, "review")])
        test(atlas, "키보드로 열고 닫기", [("pass", "포커스 복귀 확인")])
        test(atlas, "360px 화면", [("pass", "가로 넘침 없음")])
        for rid, title, action in ((atlas, "360px 화면", "pass"), (docent, "출처 링크 확인", "pass"), (run, "같은 LOT 재발행", "fail"), (run, "월별 불량률 차트 추가", "create")):
            add("audit_log", run_id=rid, entity="changes" if action == "create" else "tests", action=action, title=title)
    return {"ok": True}
