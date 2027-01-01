"""백업과 복원. 비공개 실험 자료(sim_*)는 넣지 않고, 복원할 때 시나리오에서 다시 만든다."""

from datetime import UTC, datetime

from psycopg import sql
from psycopg.types.json import Jsonb

from ..store import StoreError
from .core import Studio, jsonable

FORMAT = 1
TABLES = ("projects", "runs", "messages", "requirements", "baselines", "changes", "tasks", "sessions", "interventions", "decisions",
          "time_entries", "fixed_costs", "costs", "holds", "tests", "artifacts", "test_results", "evaluations", "reviews", "availability", "audit_log")


def _columns(cur) -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {t: {} for t in TABLES}
    for r in cur.execute("SELECT table_name, column_name, data_type FROM information_schema.columns WHERE table_schema = 'studio'"):
        if r["table_name"] in out:
            out[r["table_name"]][r["column_name"]] = r["data_type"]
    return out


def _alone(s: Studio, cur) -> None:
    """백업은 Studio 기록 전체를 담고 복원은 전체를 바꾼다. 다른 작업 공간의 기록이 있으면 섞이거나 지워진다."""
    if cur.execute("SELECT 1 FROM (SELECT workspace_id FROM studio.projects UNION ALL SELECT workspace_id FROM studio.fixed_costs "
                   "UNION ALL SELECT workspace_id FROM studio.costs) x WHERE workspace_id <> %s LIMIT 1", [s.ws(cur)]).fetchone():
        raise StoreError("CONFLICT", "이 DB에 다른 작업 공간의 Studio 기록이 있어 Studio 백업과 복원을 쓸 수 없습니다. 전체 DB 백업(pg_dump)을 쓰세요.")


def export(s: Studio) -> dict:
    with s.tx() as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        _alone(s, cur)
        data = {t: cur.execute(f"SELECT * FROM studio.{t} ORDER BY id").fetchall() for t in TABLES}
        for row in (row for rows in data.values() for row in rows):
            row.pop("workspace_id", None)
        doc = jsonable({"format": "navv6-studio", "version": FORMAT, "exported_at": datetime.now(UTC), "settings": s.settings(cur), "tables": data})
        s.audit(cur, None, "settings", None, "backup", "Studio 백업")
        return doc


def _check(cur, doc: dict) -> dict:
    if not isinstance(doc, dict) or doc.get("format") != "navv6-studio":
        raise StoreError("INVALID", "Studio 백업 파일이 아닙니다.")
    if doc.get("version") != FORMAT:
        raise StoreError("INVALID", f"지원하지 않는 백업 버전입니다: {doc.get('version')}")
    tables, cols = doc.get("tables"), _columns(cur)
    if isinstance(tables, dict):
        tables.setdefault("fixed_costs", [])  # 월 고정비가 생기기 전의 백업
    if not isinstance(tables, dict) or set(tables) != set(TABLES) or not isinstance(doc.get("settings"), dict):
        raise StoreError("INVALID", "백업 파일에 빠지거나 모르는 표가 있습니다.")
    for t, rows in tables.items():
        if not isinstance(rows, list) or any(not isinstance(r, dict) or set(r) - set(cols[t]) for r in rows):
            raise StoreError("INVALID", f"'{t}' 표의 형식이 맞지 않습니다.")
    return cols


def preview(s: Studio, doc: dict) -> dict:
    with s.tx() as cur:
        _check(cur, doc)
        return {"exported_at": doc.get("exported_at"), "tables": [
            {"name": t, "current": cur.execute(f"SELECT count(*) AS n FROM studio.{t}").fetchone()["n"], "incoming": len(doc["tables"][t])} for t in TABLES],
            "projects": [p.get("title") for p in doc["tables"]["projects"]]}


def restore(s: Studio, doc: dict) -> dict:
    """지금 기록을 모두 지우고 바꾼다. 하나라도 실패하면 원래대로 돌아간다."""
    with s.tx() as cur:
        cols = _check(cur, doc)
        _alone(s, cur)
        ws = cur.execute("SELECT id FROM public.workspaces WHERE key = %s", [s.workspace]).fetchone()["id"]
        cur.execute(sql.SQL("TRUNCATE {} CASCADE").format(sql.SQL(", ").join(sql.Identifier("studio", t) for t in TABLES)))
        links = []
        for t in TABLES:
            for row in doc["tables"][t]:
                row = dict(row)
                if t == "projects":
                    row |= {"share_plan": False, "share_evaluation": False, "share_business": "off"}
                if t in ("projects", "fixed_costs") or t == "costs" and row.get("run_id") is None:
                    row["workspace_id"] = ws
                for ref in ("baseline_run_id", "depends_on"):  # 뒤에 오는 행을 가리킬 수 있어 마지막에 잇는다
                    if row.get(ref) is not None:
                        links.append((t, ref, row.pop(ref), row["id"]))
                cur.execute(sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
                    sql.Identifier("studio", t), sql.SQL(", ").join(map(sql.Identifier, row)), sql.SQL(", ").join([sql.Placeholder()] * len(row))),
                    [Jsonb(v) if cols[t][k] == "jsonb" and v is not None else v for k, v in row.items()])
            cur.execute(f"SELECT setval(pg_get_serial_sequence('studio.{t}', 'id'), coalesce((SELECT max(id) FROM studio.{t}), 0) + 1, false)")
        for t, ref, target, row_id in links:
            cur.execute(f"UPDATE studio.{t} SET {ref} = %s WHERE id = %s", [target, row_id])
        cur.execute("UPDATE studio.settings SET data = %s", [Jsonb(doc["settings"])])
        for run in cur.execute("SELECT * FROM studio.runs WHERE scenario_key IS NOT NULL").fetchall():
            from . import sim
            if run["scenario_key"] not in sim.SCENARIOS:
                raise StoreError("INVALID", f"모르는 시나리오입니다: {run['scenario_key']}")
            sim.rebuild(cur, run)
        # 백업 파일에 담긴 설정만으로 외부 모델 호출을 시작하지 않는다.
        for row in cur.execute("SELECT DISTINCT run_id FROM studio.audit_log WHERE entity='ai_setting' "
                               "AND run_id IS NOT NULL").fetchall():
            s.audit(cur, row["run_id"], "ai_setting", row["run_id"], "restore", "복원 후 자동 검토 끔",
                    after={"enabled": False})
        s.audit(cur, None, "settings", None, "restore", after={"exported_at": doc.get("exported_at")})
        return {"ok": True, "projects": len(doc["tables"]["projects"])}
