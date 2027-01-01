# ThinkLayer 엔진

결정, 실패, 검증, 진행 상황을 PostgreSQL에 쌓고 Claude Code와 Codex가 MCP로 함께 쓰는 기록 엔진이다.
작업 배정, 에이전트 간 인계, 예약 실행은 [Orca](https://github.com/stablyai/orca)를 쓰고 여기서 다시 만들지 않는다.

## 구조

```
작업 공간(workspace)   격리 경계. 내부용 하나, 고객마다 하나
└─ 프로젝트             infra · product · client
   ├─ 항목(item)        요구사항 · 제약 · 결정 · 선호. 버전으로 쌓이고 사람이 승인
   ├─ 실행(run)         에이전트의 작업 시도. Orca 작업 ID와 연결
   └─ 이력(event)       시도 · 실패 · 수정 · 검증 · 변경 · 모르는 개념. 추가만 가능
```

| 규칙 | 지키는 방법 |
|---|---|
| 확정값은 사람만 바꾼다 | 에이전트 계정에는 승인·확정 권한이 없다 |
| 고객끼리 섞이지 않는다 | PostgreSQL 행 수준 보안으로 작업 공간 밖의 행을 숨긴다 |
| 이력은 고칠 수 없다 | 에이전트 계정에는 이력 수정·삭제 권한이 없다 |
| 검증 없이 성공이라 하지 않는다 | 마지막 검증이 통과하고 실패가 해결되어야 `succeeded`로 끝난다 |

## 설치

Docker와 [uv](https://docs.astral.sh/uv/)가 필요하다. `engine/`에서 실행한다.

```sh
cp .env.example .env            # THINKLAYER_DB_PASSWORD를 채운다
docker compose up -d --wait
uv tool install .

export THINKLAYER_DATABASE_URL='postgresql://thinklayer:비밀번호@127.0.0.1:5432/thinklayer'
thinklayer db migrate
thinklayer workspace add navv6 --name "NAVV6" --kind internal
thinklayer project add thinklayer --name "ThinkLayer" --kind infra
thinklayer project add ai-docent --name "AI Docent" --kind product
thinklayer db agent-login       # 에이전트용 접속 정보. 다시 실행하면 이전 비밀번호는 못 쓴다
```

Windows 노트북은 [Windows 설치](../docs/thinklayer/06-WINDOWS.md)의 명령을 그대로 쓴다. 다른 명령을 PowerShell에서 실행할 때는 `cp` 대신 `Copy-Item`, `export 이름='값'` 대신 `$env:이름='값'`을 쓴다.

관리자 접속 정보(`THINKLAYER_DATABASE_URL`)는 사람이 쓰는 터미널에만 둔다. 에이전트가 같은 운영체제 계정으로
실행되어 이 값을 읽을 수 있으면 승인 규칙을 우회할 수 있다.

## 에이전트 연결

MCP 서버로 `thinklayer mcp`를 등록한다. Orca에서는 한 번만 등록하면 된다. 자세한 순서는 [Orca 연결과 인계 시험](../docs/thinklayer/03-ORCA.md)을 따른다.

| 환경 변수 | 값 |
|---|---|
| `THINKLAYER_AGENT_URL` | `db agent-login`이 출력한 값 |
| `THINKLAYER_WORKSPACE` | `navv6` |
| `THINKLAYER_ACTOR` | 선택. 비우면 접속한 도구에 따라 `claude`, `codex`로 기록 |

외주는 고객마다 작업 공간과 MCP 등록을 따로 만들고, 그 고객의 저장소에서만 켠다.

```sh
thinklayer workspace add 고객키 --name "고객 이름" --kind client
thinklayer -w 고객키 project add site --name "소개 사이트" --kind client
```

키에는 영문 소문자, 숫자, 하이픈만 쓴다.

## Project MCP

프로젝트 현황은 별도 [Project MCP](../project-mcp/README.md)가 읽는다. 저장소 루트에서 `uv tool install ./project-mcp`로 설치한다. Studio와 ThinkLayer가 같은 조회 코드를 사용하므로 엔진을 설치할 때도 저장소의 `project-mcp/` 폴더가 필요하다. 에이전트에 연결하는 방법은 [Orca 연결](../docs/thinklayer/03-ORCA.md)에 있다.

## 나머지 MCP

[Knowledge](../knowledge-mcp/README.md), [Evaluation](../evaluation-mcp/README.md), [Data](../data-mcp/README.md), [Business](../business-mcp/README.md)도 각각 따로 설치하는 읽기 전용 서버다. 등록과 공유는 Studio의 MCP 화면에서 사람이 한다. 엔진 0.6.0은 0010 마이그레이션이 필요하므로 새 버전을 설치하면 바로 `thinklayer db migrate`를 실행한다.

Studio의 **상태** 화면에서 DB, MCP 서버, 로그 수집, 등록한 자료를 확인한다.

## 사람이 쓰는 명령

```sh
thinklayer context ai-docent                       # 승인할 것, 실패, 진행 상황
thinklayer item approve ai-docent engine 2         # 버전 2를 확정
thinklayer item reject ai-docent engine 3 --reason "너무 복잡함"
thinklayer search "한국어 검색"                     # 모든 프로젝트의 과거 기록
thinklayer check-handoff ai-docent task_7          # 에이전트 간 인계가 완료되었는지 판정
thinklayer replay ai-docent 12                     # 실패 12의 재현 명령 확인. --yes를 붙이면 실행
thinklayer finish ai-docent 7 cancelled --summary "재부팅으로 중단"
thinklayer gaps                                    # Curio 학습 주제 후보
```

## Studio

프로젝트와 외주를 관리하는 화면이다. Node.js 22가 있으면 화면을 빌드한 뒤 설치한다.

```sh
cd ../studio && npm ci && npm run build && cd ../engine
uv tool install --force --reinstall .
thinklayer db migrate
thinklayer studio            # 터미널에 나온 링크를 브라우저에서 연다. 예시를 넣으려면 --demo
```

- 링크의 접속 키는 시작할 때마다 바뀐다. 고정하려면 `THINKLAYER_STUDIO_KEY`를 정하되 에이전트에게 넘기지 않는다.
- 월 매출 목표와 본업 시간은 비어 있다. 설정과 일정 화면에서 직접 넣는다. 데이터베이스에만 저장된다.
- 설정의 백업은 Studio 기록만 담는다. 전체 백업은 아래 방법을 쓴다.
- 계획 탭에서 최초 계획을 저장하면 작업 결과와 소요 시간을 대조할 수 있다. 선택 기능인 AI 자동 검토는 PC의 Claude Code 로그인과 사용량을 쓰고 실행 자료를 Claude에 전송한다. 허용된 자료만 사용한다. 분석 탭에서 프로젝트별 누적 성과를 확인한다.
- 화면을 고칠 때는 `THINKLAYER_STUDIO_KEY`를 정해 서버를 켜고 접속 링크를 한 번 연 뒤 `studio/`에서 `npm run dev`를 실행한다.

처음부터 다시 시작하려면 모든 기록이 지워지는 `docker compose down -v` 뒤에 설치 순서를 다시 따른다. 먼저 백업한다.

디자인 근거와 계산 규칙은 [Studio 문서](../docs/thinklayer/05-STUDIO.md)에 있다.

## 백업과 복원

```sh
docker compose exec db pg_dump -U thinklayer -Fc -f /tmp/thinklayer.dump thinklayer
docker compose cp db:/tmp/thinklayer.dump thinklayer.dump

# 새 서버: 역할은 백업에 들어 있지 않으므로 먼저 만든다
docker compose exec db psql -U thinklayer -c 'CREATE ROLE thinklayer_agent NOLOGIN'
docker compose cp thinklayer.dump db:/tmp/thinklayer.dump
docker compose exec db pg_restore -U thinklayer -d thinklayer --exit-on-error /tmp/thinklayer.dump
thinklayer db agent-login
```

## 시험

DB와 역할을 만들 수 있는 PostgreSQL 16 계정이 필요하다. 시험용 DB를 새로 만들고 끝나면 지운다.

```sh
THINKLAYER_TEST_URL="$THINKLAYER_DATABASE_URL" uv run pytest

cd ../studio                 # 화면 시험. DB studio_e2e_8798을 지우고 새로 만든다
npm ci && npm run lint && npm run build
npx playwright install chromium
THINKLAYER_TEST_URL="$THINKLAYER_DATABASE_URL" npm run e2e
```

## 한계

- 비밀값 가리기는 흔한 형식만 찾는다. 고객 개인정보는 걸러내지 못한다.
- 검색은 단어 일치 방식이다. 의미 검색은 M4에서 추가한다.
- 실행하지 않은 검증을 통과했다고 거짓으로 기록하는 것까지는 막지 못한다. 중요한 실패는 `replay`로 직접 확인한다.
