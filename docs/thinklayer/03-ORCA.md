# Orca 연결과 인계 시험

2026-12-31 · Orca 메뉴 이름은 공식 문서 기준이며 버전에 따라 다를 수 있다.

## 1. 연결

1. [엔진 안내](../../engine/README.md)의 설치를 마친다. Windows는 [Windows 설치](06-WINDOWS.md)를 따른다.
2. Orca에서 **Settings → MCP servers → Custom server**에 `thinklayer mcp`를 붙여 넣는다. 버전에 따라 **Skills & MCP** 안에 있다.
3. **Edit details**에서 환경 변수를 넣는다. `THINKLAYER_ACTOR`는 넣지 않는다.
   - `THINKLAYER_AGENT_URL`: `thinklayer db agent-login`이 출력한 값
   - `THINKLAYER_WORKSPACE`: `navv6`
4. **Agents**에서 Claude Code와 Codex를 모두 켠다.
5. **Advanced → Share one process across agents**는 끈다. 켜면 두 에이전트의 이름이 구분되지 않을 수 있다.
6. 새 채팅에서 `/mcp`로 연결을 확인한다. 실행 중이던 터미널 에이전트는 다시 시작해야 한다.

### 프로젝트 현황 조회

[Project MCP](../../project-mcp/README.md)를 설치한 뒤 별도 Custom server에 명령 `project-mcp`를 등록한다. 기존 `thinklayer mcp`는 그대로 둔다. 같은 작업 공간의 두 서버에서 `THINKLAYER_AGENT_URL`과 `THINKLAYER_WORKSPACE`를 일치시킨다. 관리자 접속 정보는 쓰지 않는다. 새 채팅에서 두 에이전트가 같은 프로젝트 키, 실행 번호, 날짜로 `get_project`를 호출하고 반환한 `fingerprint`를 비교한다. 다르면 `compare_reports`로 어느 영역이 바뀌었는지 확인한다. 각각 결과를 새로 읽은 경우만 실제 에이전트 대조로 기록한다.

### 나머지 MCP

[Knowledge](../../knowledge-mcp/README.md), [Evaluation](../../evaluation-mcp/README.md), [Data](../../data-mcp/README.md), [Business](../../business-mcp/README.md)도 같은 방법으로 각각 Custom server에 등록한다. 명령은 `knowledge-mcp`, `evaluation-mcp`, `data-mcp`, `business-mcp`이고 환경 변수 두 개는 `thinklayer`와 같다. 필요한 것만 켠다.

## 2. Claude Code → Codex 시험

저장소 파일은 바꾸지 않는다. Orca에서 이 저장소의 Claude Code 채팅을 새로 열고 보낸다.

> ThinkLayer MCP로 인계를 시험하자. 저장소 파일은 수정하지 마.
> 프로젝트는 thinklayer, task_ref는 handoff-1이야.
> 1. get_context를 부르고 start_run으로 시작해.
> 2. engine/tests의 파일 수를 실제로 세고, 센 방법과 결과를 change로 기록해.
> 3. finish_run을 handed_off로 부르고, next_step에 "다른 방법으로 다시 세어 결과가 같은지 검증"이라고 남겨.

끝나면 채팅의 **Hand Off to Agent**에서 Codex를 고르고 보낸다.

> 이어서 해줘. 저장소 파일은 수정하지 마.
> 프로젝트 thinklayer, task_ref handoff-1로 get_context를 불러 이전 실행과 다음 할 일을 확인해.
> start_run에 같은 task_ref와 이전 실행의 id를 continues_run_id로 넣어 시작해.
> 다음 할 일을 실제로 수행하고 결과를 verification으로 기록해. 통과하면 succeeded로 끝내.

터미널에서 판정한다.

```sh
thinklayer check-handoff thinklayer handoff-1
```

`"passed": true`이고 `from_actor`가 `claude`, `to_actor`가 `codex`이면 성공이다.

## 3. Codex → Claude Code 시험

task_ref를 `handoff-2`로 바꾸고 순서를 반대로 한다.

```sh
thinklayer check-handoff thinklayer handoff-2
```

## 4. 한도 도달 시 자동 인계

Orca의 **Hand Off to Agent**는 사람이 눌러야 한다. 한도에 걸린 에이전트의 작업을 자동으로 넘기려면 [한도 자동 인계 플러그인](../../orca-plugins/limit-handoff/README.md)을 켠다. Claude Code와 Codex는 서로 넘기고, 다른 에이전트는 플러그인 설정의 순서에 넣으면 이어받는다.

한도에 걸린 에이전트는 `finish_run`을 부를 수 없어 실행이 `running`으로 남는다. 이어받은 에이전트는 그 실행을 `continues_run_id`로 연결한다. 따라서 `check-handoff`의 통과 조건인 `handed_off`에는 해당하지 않는다.

## 5. 휴대폰과 재부팅

- Orca 휴대폰 앱에서 새 작업을 지시하고 `thinklayer context thinklayer`에 기록되는지 본다.
- 재부팅하면 실행 중이던 에이전트는 종료된다. DB가 다시 켜졌는지 확인하고, `running`으로 남은 실행은 `thinklayer finish`로 닫는다.

## 문제가 생기면

| 증상 | 확인할 것 |
|---|---|
| MCP를 찾지 못함 | 터미널에서 `thinklayer --help`가 되는지. 안 되면 `uv tool update-shell` 후 Orca 재시작 |
| 에이전트용 접속 정보가 아니라는 오류 | 관리자 URL 대신 `db agent-login` 출력값 사용 |
| 프로젝트를 찾지 못함 | `thinklayer project list`와 `THINKLAYER_WORKSPACE` |
| `from_actor`와 `to_actor`가 같음 | 프로세스 공유 설정을 끄고 새 채팅으로 다시 시험 |

## 5. 교차 검증

작업을 마친 뒤 같은 작업 공간에서 다른 에이전트를 열고 다음과 같이 지시한다.

> ThinkLayer의 get_context에서 to_review를 보고 가장 최근 실행을 교차 검증해. 확정 사항과 맞는지 보고 시험을 직접 실행해. 파일은 고치지 말고 결과와 찾은 문제만 기록해.

결과는 `reviews_run_id`로 원래 실행에 연결되고 Studio의 개발 탭에 나온다.
