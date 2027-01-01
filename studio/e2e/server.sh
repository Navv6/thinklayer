#!/usr/bin/env bash
# 시험용 데이터베이스(studio_e2e_포트)를 새로 만들고 Studio를 켠다.
set -euo pipefail
: "${THINKLAYER_TEST_URL:?관리자 접속 주소가 필요합니다}"
cd "$(dirname "$0")/.."
# 개발자의 실제 에이전트 기록을 읽지 않게 빈 폴더를 가리킨다.
rm -rf test-results/agents && mkdir -p test-results/agents
export CODEX_HOME="$PWD/test-results/agents/codex" CLAUDE_CONFIG_DIR="$PWD/test-results/agents/claude"
cd ../engine
export THINKLAYER_DATABASE_URL STUDIO_PORT="${STUDIO_PORT:-8798}"
THINKLAYER_DATABASE_URL=$(uv run python - <<'PY'
import os
import psycopg
from psycopg.conninfo import conninfo_to_dict, make_conninfo
url, db = os.environ["THINKLAYER_TEST_URL"], f"studio_e2e_{int(os.environ['STUDIO_PORT'])}"
with psycopg.connect(url, autocommit=True) as conn:
    conn.execute(f"DROP DATABASE IF EXISTS {db} WITH (FORCE)")
    conn.execute(f"CREATE DATABASE {db}")
print(make_conninfo(**{**conninfo_to_dict(url), "dbname": db}))
PY
)
uv run thinklayer db migrate
exec uv run thinklayer studio --port "$STUDIO_PORT" --tailscale-host laptop.tail1234.ts.net
