# Evaluation MCP

실행, 시험, AI 응답이 근거를 갖췄는지 점검한다. ThinkLayer 엔진과 별도로 설치하는 읽기 전용 stdio 서버다. Studio가 꺼져 있어도 실행된다.

## 설치와 연결

1. 저장소 루트에서 `uv tool install ./evaluation-mcp`를 실행한다.
2. [엔진](../engine/README.md)에서 `thinklayer db migrate`로 0010까지 적용한다.
3. MCP 클라이언트에 명령 `evaluation-mcp`를 등록한다. `THINKLAYER_AGENT_URL`과 `THINKLAYER_WORKSPACE`는 ThinkLayer MCP와 같은 값을 쓴다. 관리자 주소는 거부한다.
4. 요구사항별 시험 결과까지 보려면 Studio의 **MCP → 에이전트에 공유**에서 평가 공유를 켠다. ThinkLayer에 연결한 일반 프로젝트만 된다.

## 도구

| 도구 | 결과 |
|---|---|
| `evaluate_run` | ThinkLayer 실행의 판정과 이유. `cross_verified` 다른 쪽도 확인함, `self_verified` 스스로 확인함, `insufficient` 근거 부족, `failed` 검증 실패 |
| `get_quality` | 요구사항마다 필수 시험의 최신 결과, 빠진 시험, 사람과 AI의 계획 대조 |
| `agent_performance` | 에이전트별 결과, 실패, 교차 검증, 소요 시간. 기본 30일 |
| `check_response` | AI 응답에서 근거 자료에 없는 숫자, 빠진 표현, 금지한 표현 |

## 범위

- 기록을 읽어 판정한다. 시험을 실행하거나 모델을 부르지 않으므로 거짓 기록은 가려내지 못한다.
- 시험이 연결되지 않은 요구사항은 통과로 보지 않는다.
- `ai_review`는 마지막으로 저장한 판정이다. 그 뒤 바뀐 산출물은 반영되지 않을 수 있으니 `at`을 확인한다.
- `check_response`는 숫자와 지정한 표현만 본다. 내용의 사실 여부는 판단하지 않는다.
- UI/UX 자동 평가와 코드 직접 검사는 없다.
