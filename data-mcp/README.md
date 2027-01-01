# Data MCP

등록한 CSV, JSON, SQLite, 공개 API를 조회하고 품질과 출처를 확인한다. ThinkLayer 엔진과 별도로 설치하는 읽기 전용 stdio 서버다. Studio가 꺼져 있어도 실행된다.

## 설치와 연결

1. 저장소 루트에서 `uv tool install ./data-mcp`를 실행한다.
2. [엔진](../engine/README.md)에서 `thinklayer db migrate`로 0010까지 적용한다.
3. MCP 클라이언트에 명령 `data-mcp`를 등록한다. `THINKLAYER_AGENT_URL`과 `THINKLAYER_WORKSPACE`는 ThinkLayer MCP와 같은 값을 쓴다. 관리자 주소는 거부한다.
4. Studio의 **MCP → 데이터 등록**에서 파일 경로나 https 주소와 출처를 넣는다. 에이전트는 등록한 키만 쓸 수 있다.

## 도구

| 도구 | 결과 |
|---|---|
| `list_data` | 키, 종류, 출처와 이용 조건 |
| `describe_data` | 표, 열, 행 수, 예시 3행 |
| `query_data` | SQLite 문법의 SELECT 하나. 최대 500행, 5초 |
| `check_data_quality` | 빈 값, 중복 행, 섞인 형식, 숫자 범위 |

결과마다 `provenance`에 출처, 파일 지문(SHA-256), 기준 시각이 붙는다.

## 범위

- CSV, JSON, API의 표 이름은 `data`다. UTF-8과 CP949를 읽는다. 50MB, 20만 행까지이고 더 크면 SQLite(500MB까지)로 등록한다.
- `005930`처럼 앞자리가 0인 값이 있는 열은 문자로 둔다.
- 원본은 바꾸지 않는다. 정제는 `query_data`의 SELECT로 하고 결과는 저장하지 않는다.
- API에는 GET만 보내고 응답을 5분 동안 다시 쓴다. 다른 주소로 넘기는 응답은 따라가지 않는다. 인증이 필요한 API와 외부 DB는 지원하지 않는다.
- 주소의 `?` 뒤는 에이전트에게 보여 주지 않지만 DB에는 저장된다. 키가 든 주소는 등록하지 않는다.
