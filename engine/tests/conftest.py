"""실제 PostgreSQL에서 시험한다. THINKLAYER_TEST_URL은 DB와 역할을 만들 수 있는 계정이어야 한다."""

import os
import secrets

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

from thinklayer import db
from thinklayer.store import Store

ADMIN = os.environ.get("THINKLAYER_TEST_URL")


@pytest.fixture(scope="session")
def urls():
    if not ADMIN:
        pytest.fail("THINKLAYER_TEST_URL이 필요합니다. engine/README.md의 '시험' 항목을 보세요.")
    name = f"tl_test_{secrets.token_hex(4)}"
    with psycopg.connect(ADMIN, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    owner = make_conninfo(ADMIN, dbname=name)
    try:
        db.migrate(owner)
        yield owner, db.create_agent_login(owner, name)
    finally:
        with psycopg.connect(ADMIN, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))
            conn.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(name)))


@pytest.fixture
def ws(urls):
    """시험마다 새 작업 공간. (사람 Store, 에이전트 Store)"""
    owner, agent = urls
    key = f"ws-{secrets.token_hex(4)}"
    human = Store(owner, key, "owner", "human")
    human.add_workspace("시험", "internal")
    human.add_project("docent", "AI Docent", "product")
    human.add_project("atlas", "Design Atlas", "product")
    return human, Store(agent, key, "claude")
