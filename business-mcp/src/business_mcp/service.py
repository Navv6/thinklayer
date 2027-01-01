"""공유한 외주만 읽는다. 발송, 계약, 청구는 하지 않는다."""
from statistics import median

from .base import Reader

WON = ("accepted", "retro")
OPEN_CHANGES = ("pending", "held", "quoted")
CLOSED = ("accepted", "retro", "lost", "stopped")


def ratio(actual, expected):
    return round(float(actual) / float(expected), 2) if actual and expected else None


class Business(Reader):
    def _all(self, run_id=None):
        with self.read() as cur:
            return [r["doc"] for r in cur.execute("SELECT * FROM public.business_engagements(%s) AS doc", [run_id])]

    def engagements(self, active=False):
        out = []
        for e in self._all():
            if active and e["status"] in CLOSED:
                continue
            out.append({**{k: e[k] for k in ("run_id", "title", "kind", "label", "status", "paused", "due_at",
                                             "virtual_day", "due_virtual_day", "target_hours", "direct_hours")},
                        "simulated": e["kind"] == "simulation",
                        "open_changes": sum(c["status"] in OPEN_CHANGES for c in e["changes"])})
        return out

    def engagement(self, run_id):
        doc = next(iter(self._all(run_id)), None)
        if not doc:
            raise ValueError("공유한 외주가 아닙니다.")
        attention = []
        if doc["status"] not in CLOSED:
            waiting = [c["title"] for c in doc["changes"] if c["status"] in OPEN_CHANGES]
            attention += [f"결정 전 변경 요청: {t}" for t in waiting]
            attention += [f"인수 기준 없음: {q['title']}" for q in doc["requirements"]
                          if q["scope"] == "in" and q["required"] and not q["acceptance"].strip()]
            if doc["cap_hours"] is not None and doc["direct_hours"] > doc["cap_hours"]:
                attention.append("직접시간 상한 초과")
            elif doc["target_hours"] and doc["direct_hours"] > doc["target_hours"]:
                attention.append("목표 시간 초과")
        return {**doc, "simulated": doc["kind"] == "simulation", "attention": attention}

    def history(self):
        """끝난 외주에서 다음 견적에 쓸 수치. 모의와 실제를 섞지 않는다."""
        out = {}
        for kind in ("live", "simulation"):
            rows = [e for e in self._all() if e["kind"] == kind and e["status"] in CLOSED]
            won = [e for e in rows if e["status"] in WON]
            plans = [x for x in (ratio(e["direct_hours"], e["target_hours"]) for e in won) if x]
            hourly = [round(e["money"]["contract_krw"] / e["direct_hours"]) for e in won
                      if e["money"] and e["money"]["contract_krw"] is not None and e["direct_hours"]]
            out[kind] = {
                "ended": len(rows), "accepted": len(won), "lost": sum(e["status"] == "lost" for e in rows),
                "stopped": sum(e["status"] == "stopped" for e in rows),
                "reasons": [{"run_id": e["run_id"], "status": e["status"], "reason": e["close_reason"]}
                            for e in rows if e["close_reason"]][:20],
                "actual_to_target": {"median": median(plans) if plans else None, "samples": len(plans)},
                "hourly_krw": {"median": round(median(hourly)) if hourly else None, "samples": len(hourly)},
                "added_hours": sum(c["delta_hours"] for e in won for c in e["changes"] if c["status"] == "agreed"),
                "returned": sum(e["returned"] for e in won)}
        return {**out, "limits": "표본이 적으면 견적 기준으로 쓰지 마세요. 시간당 금액은 비용을 빼기 전입니다."}
