"""최초 계획이 있는 종료 실행을 프로젝트별로 누적한다. 월 필터와 독립적이다."""
from collections import Counter

from . import ai_review, plan
from .core import PASSED


def projects(cur, runs, metrics):
    ids = [r["id"] for r in runs if r["ended_at"]]
    planned = {row["run_id"] for row in cur.execute(
        "SELECT run_id FROM studio.audit_log WHERE run_id=ANY(%s) AND entity='implementation_plan'", [ids])}
    returned = {row["run_id"] for row in cur.execute(
        "SELECT DISTINCT run_id FROM studio.reviews WHERE run_id=ANY(%s) AND result='returned'", [ids])}
    newest = {a["id"] for a in cur.execute(
        "SELECT DISTINCT ON (run_id,name) id FROM studio.artifacts WHERE run_id=ANY(%s) "
        "ORDER BY run_id,name,version DESC", [ids])}
    groups = {}
    for run in sorted(runs, key=lambda r: (bool(r["ended_at"]), r["ended_at"], r["id"]), reverse=True):
        rid, project = run["id"], run["project_id"]
        group = groups.setdefault(project, {"project_id": project, "title": run["project_title"],
                                           "ended": 0, "active": 0, "totals": Counter(), "history": []})
        if not run["ended_at"]:
            group["active"] += 1
            continue
        group["ended"] += 1
        if rid not in planned:
            continue
        initial = plan.read(cur, rid)
        ai, _ = ai_review.state(cur, rid, run, initial, historical=True)
        findings = ai.get("findings", []) if ai["status"] == "ready" else []
        human = {int(key): review["verdict"] for key, review in initial["reviews"].items()
                 if not review["artifact_id"] or review["artifact_id"] in newest}
        paired = [f for f in findings if f["task"] in human and f["verdict"] != "unknown"]
        m = metrics[rid]
        touches = sum(m["interventions"].values())
        matches = sum(f["verdict"] == "match" for f in findings)
        agreed = sum(human[f["task"]] == f["verdict"] for f in paired)
        rework = rid in returned or "rework" in m["by_category"]
        passed = run["status"] in PASSED and m["checks_total"] > 0 and m["checks_total"] == m["checks_passed"]
        clean = (passed and not touches and not rework and matches == len(initial["tasks"])
                 and agreed == len(paired) and not m["by_category"].keys() - {"review"})
        score = dict(planned=1, assessed=int(bool(findings)), tasks=len(initial["tasks"]),
                     evaluated=len(findings), matches=matches, unknown=sum(f["verdict"] == "unknown" for f in findings),
                     compared=len(paired), agreed=agreed, rework=int(rework), clean=int(clean),
                     touches=touches, minutes=m["intervention_minutes"], passed=int(passed))
        group["totals"].update(score)
        group["history"].append({"id": rid, "label": run["label"], "ended_at": run["ended_at"],
                                 "status": run["status"], "ai_status": ai["status"], **score})
    return list(groups.values())
