"""기록된 근거만으로 판정한다. 시험을 실행하거나 모델을 부르지 않는다."""
import re
from statistics import median

from .base import Reader

NUMBER = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?")


def numbers(text):
    return {n.replace(",", "") for n in NUMBER.findall(text)}


def check_response(response, context, must_include=(), must_not_include=()):
    """AI 응답을 근거 자료와 대조한다. 자료에 없는 숫자와 빠진 내용만 찾고 문장의 뜻은 판단하지 않는다."""
    if not response.strip() or not context.strip():
        raise ValueError("응답과 근거 자료가 모두 필요합니다.")
    low = response.casefold()
    known = numbers(context)
    found = {
        "unsupported_numbers": sorted(numbers(response) - known),
        "missing": [x for x in must_include if x.casefold() not in low],
        "forbidden": [x for x in must_not_include if x.casefold() in low],
    }
    return {"passed": not any(found.values()), **found,
            "limits": "숫자와 지정한 표현만 확인했습니다. 내용의 사실 여부는 따로 검토하세요."}


def coverage(doc):
    """요구사항마다 연결된 필수 시험의 최신 결과를 모은다. 시험이 없으면 통과로 보지 않는다."""
    if doc is None:
        return None
    required = [t for t in doc["tests"] if t["required"]]
    rows = []
    for q in doc["requirements"]:
        results = [t["result"] for t in required if t["requirement_id"] == q["id"]]
        state = ("untested" if not results else "failed" if "fail" in results
                 else "passed" if all(r == "pass" for r in results) else "incomplete")
        rows.append({**q, "state": state, "tests": len(results)})
    passed = sum(t["result"] == "pass" for t in required)
    failed = sum(t["result"] == "fail" for t in required)
    gaps = [q["id"] for q in rows if q["required"] and q["state"] != "passed"]
    return {**doc, "requirements": rows, "gaps": gaps,
            "summary": {"required": len(required), "passed": passed, "failed": failed,
                        "not_run": len(required) - passed - failed},
            "verdict": "failed" if failed else "passed" if required and not gaps and passed == len(required) else "insufficient"}


class Evaluation(Reader):
    def quality(self, project, run_id=None):
        with self.read() as cur:
            self.project_id(cur, project)
            doc = cur.execute("SELECT public.project_evaluation(%s,%s) AS doc", [project, run_id]).fetchone()["doc"]
        if doc is None and run_id is not None:
            raise ValueError("이 프로젝트에서 평가를 공유한 실행이 아닙니다.")
        return coverage(doc)

    def run(self, project, run_id):
        """ThinkLayer 실행 하나의 성공 주장을 기록과 대조한다."""
        with self.read() as cur:
            pid = self.project_id(cur, project)
            run = cur.execute("SELECT id,goal,actor,status,summary,started_at,ended_at FROM public.runs "
                              "WHERE project_id=%s AND id=%s", [pid, run_id]).fetchone()
            if not run:
                raise ValueError("이 프로젝트에 해당 실행이 없습니다.")
            own = cur.execute("""
                SELECT title,outcome,reproduce,created_at FROM public.events
                WHERE project_id=%s AND run_id=%s AND kind='verification' AND NOT data ? 'reviews_run_id' ORDER BY id
            """, [pid, run_id]).fetchall()
            failures = cur.execute("SELECT id,title,state FROM public.failures WHERE project_id=%s AND run_id=%s "
                                   "AND state<>'resolved' ORDER BY id", [pid, run_id]).fetchall()
            review = cur.execute("""
                SELECT actor,title,outcome,reproduce,created_at FROM public.events
                WHERE project_id=%s AND kind='verification' AND data->>'reviews_run_id'=%s AND actor<>%s
                ORDER BY id DESC LIMIT 1
            """, [pid, str(run_id), run["actor"]]).fetchone()
        last = own[-1] if own else None
        checks = [
            {"check": "통과한 검증이 마지막 기록이다", "ok": bool(last and last["outcome"] == "passed")},
            {"check": "검증을 다시 실행할 방법이 있다", "ok": bool(last and (last["reproduce"] or "").strip())},
            {"check": "해결되지 않은 실패가 없다", "ok": not failures},
            {"check": "다른 에이전트나 사람이 확인했다", "ok": bool(review and review["outcome"] == "passed")},
        ]
        if (last and last["outcome"] == "failed") or (review and review["outcome"] == "failed"):
            verdict = "failed"
        elif all(c["ok"] for c in checks):
            verdict = "cross_verified"
        else:
            verdict = "self_verified" if checks[0]["ok"] and checks[2]["ok"] else "insufficient"
        return {"run": run, "verdict": verdict, "checks": checks, "verifications": own,
                "open_failures": failures, "cross_review": review}

    def agents(self, project=None, days=30):
        """에이전트별 기록 집계. 맡은 작업의 난도가 달라 순위로 쓰지 않는다."""
        if not 1 <= days <= 3650:
            raise ValueError("기간은 1~3650일로 지정하세요.")
        with self.read() as cur:
            pid = self.project_id(cur, project) if project else None
            arg = {"p": pid, "d": days}
            scope = "workspace_id=public.current_workspace_id() AND (%(p)s::bigint IS NULL OR project_id=%(p)s)"
            runs = cur.execute(f"SELECT id,actor,status,started_at,ended_at FROM public.runs WHERE {scope} "
                               "AND started_at>=now()-make_interval(days=>%(d)s)", arg).fetchall()
            failures = cur.execute(f"SELECT run_id,state FROM public.failures WHERE {scope} "
                                   "AND run_id IS NOT NULL", arg).fetchall()
            reviews = cur.execute(f"""
                SELECT DISTINCT ON (data->>'reviews_run_id') data->>'reviews_run_id' AS target,outcome,actor
                FROM public.events WHERE {scope} AND kind='verification' AND data ? 'reviews_run_id'
                ORDER BY data->>'reviews_run_id',id DESC
            """, arg).fetchall()
        out = {}
        owner = {r["id"]: r["actor"] for r in runs}
        for r in runs:
            a = out.setdefault(r["actor"], {"agent": r["actor"], "runs": 0, "status": {}, "failures": 0,
                                            "unresolved": 0, "reviewed": 0, "review_failed": 0, "minutes": []})
            a["runs"] += 1
            a["status"][r["status"]] = a["status"].get(r["status"], 0) + 1
            if r["ended_at"]:
                a["minutes"].append((r["ended_at"] - r["started_at"]).total_seconds() / 60)
        for f in failures:
            if f["run_id"] in owner:
                a = out[owner[f["run_id"]]]
                a["failures"] += 1
                a["unresolved"] += f["state"] != "resolved"
        for v in reviews:
            target = owner.get(int(v["target"])) if v["target"].isdigit() else None
            if target and target != v["actor"]:
                out[target]["reviewed"] += 1
                out[target]["review_failed"] += v["outcome"] == "failed"
        for a in out.values():
            minutes = a.pop("minutes")
            a["median_minutes"] = round(median(minutes), 1) if minutes else None
        return sorted(out.values(), key=lambda a: -a["runs"])
