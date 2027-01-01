"""연결, 마이그레이션, 에이전트 로그인 관리."""

import hashlib
import secrets
from importlib.resources import files

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

LOCK_ID = 7_410_001


def migrate(url: str) -> list[str]:
    """적용되지 않은 마이그레이션을 순서대로 실행한다. 하나라도 실패하면 전부 되돌린다."""
    applied = []
    with psycopg.connect(url) as conn:
        conn.execute("SELECT pg_advisory_xact_lock(%s)", [LOCK_ID])
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations "
            "(name text PRIMARY KEY, sha256 text NOT NULL, applied_at timestamptz NOT NULL DEFAULT now())"
        )
        done = dict(conn.execute("SELECT name, sha256 FROM schema_migrations").fetchall())
        scripts = sorted(
            (f for f in files("thinklayer").joinpath("migrations").iterdir() if f.name.endswith(".sql")),
            key=lambda f: f.name,
        )
        for script in scripts:
            body = script.read_text(encoding="utf-8")
            digest = hashlib.sha256(body.encode()).hexdigest()
            if script.name in done:
                if done[script.name] != digest:
                    raise RuntimeError(f"이미 적용된 마이그레이션이 변경되었습니다: {script.name}")
                continue
            conn.execute(body)
            conn.execute("INSERT INTO schema_migrations (name, sha256) VALUES (%s, %s)", [script.name, digest])
            applied.append(script.name)
    return applied


def state(url: str) -> dict:
    """이 코드의 마이그레이션과 DB에 적용된 것을 비교한다. 바꾸지 않는다."""
    with psycopg.connect(url) as conn:
        done = dict(conn.execute("SELECT name, sha256 FROM schema_migrations").fetchall())
    have = {f.name: hashlib.sha256(f.read_text(encoding="utf-8").encode()).hexdigest()
            for f in files("thinklayer").joinpath("migrations").iterdir() if f.name.endswith(".sql")}
    return {"applied": len(done), "missing": sorted(have.keys() - done.keys()), "newer": sorted(done.keys() - have.keys()),
            "changed": sorted(n for n in have.keys() & done.keys() if have[n] != done[n])}


def create_agent_login(url: str, name: str) -> str:
    """에이전트 전용 로그인을 만들고 접속 정보를 돌려준다. 이미 있으면 비밀번호를 교체한다."""
    password = secrets.token_urlsafe(24)
    with psycopg.connect(url) as conn:
        row = conn.execute(
            "SELECT pg_has_role(oid, 'thinklayer_agent', 'MEMBER') AND NOT rolsuper FROM pg_roles WHERE rolname = %s",
            [name],
        ).fetchone()
        if row and not row[0]:
            raise ValueError(f"'{name}'은 에이전트용이 아닌 기존 역할입니다. 다른 이름을 쓰세요.")
        verb = "ALTER" if row else "CREATE"
        conn.execute(
            sql.SQL(verb + " ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(name), sql.Literal(password))
        )
        conn.execute(sql.SQL("GRANT thinklayer_agent TO {}").format(sql.Identifier(name)))
        info = conninfo_to_dict(url)
        host = info.get("host") or conn.info.host
        port = info.get("port") or conn.info.port
        return make_conninfo(host=host, port=port, dbname=conn.info.dbname, user=name, password=password)


def assert_agent_role(url: str) -> None:
    """MCP가 관리자 계정으로 실행되어 승인·격리 규칙을 우회하는 것을 막는다."""
    with psycopg.connect(url) as conn:
        row = conn.execute(
            "SELECT rolsuper OR rolbypassrls OR has_table_privilege('approvals', 'INSERT') "
            "FROM pg_roles WHERE rolname = current_user"
        ).fetchone()
        if row[0]:
            raise RuntimeError("에이전트용 접속 정보가 아닙니다. 'thinklayer db agent-login'으로 만든 값을 쓰세요.")
