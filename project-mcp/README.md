# Project MCP

ThinkLayer 엔진과 별도 패키지로 설치하는 읽기 전용 stdio 서버다. Studio 프로세스가 꺼져 있어도 실행된다. 현재는 같은 PostgreSQL의 프로젝트 키, 승인된 항목, 실행 기록과 공유한 계획을 사용한다. GitHub는 공개 저장소만 조회한다.

## 설치와 연결

1. 저장소 루트에서 `uv tool install ./project-mcp`를 실행한다. 기존 설치본을 교체할 때는 실행 중인 서버를 먼저 닫는다.
2. [엔진](../engine/README.md)에서 `thinklayer db migrate`로 0009까지 적용한다. Studio와 엔진을 빌드할 때도 이 폴더가 필요하다. 엔진 휠에 같은 조회 코드를 포함한다.
3. MCP 클라이언트에서 명령 `project-mcp`를 별도 서버로 등록한다. 환경 변수 `THINKLAYER_AGENT_URL`, `THINKLAYER_WORKSPACE`는 같은 작업 공간의 ThinkLayer MCP와 맞춘다. 새 비밀번호를 발급할 필요가 없다. 관리자 주소는 거부한다.
4. Studio의 일반 프로젝트에서 **Project MCP → ThinkLayer 연결**로 엔진 프로젝트를 고른다. PC의 **저장소와 공유 설정**에 공개 저장소를 입력한다. 계획 공유는 별도로 선택한다. 켜면 같은 작업 공간의 에이전트가 해당 프로젝트의 모든 실행 계획을 읽을 수 있다. 엔진 연결 변경과 Studio 백업 복원은 공유를 끈다.

프로젝트는 Studio의 표시 이름이 아닌 엔진 키로 조회한다. 모의 외주·데모는 공유할 수 없다. Studio 테이블의 직접 조회 권한은 부여하지 않는다. Project MCP의 도구는 읽기 전용 트랜잭션만 쓰고 GitHub에 GET만 보낸다. 기존 ThinkLayer 계정 자체에는 기존 기록 권한이 있으므로 접속 정보는 클라이언트의 비밀값으로 보관한다.

## 조회 도구

| 도구 | 입력과 결과 |
|---|---|
| `list_projects` | 현재 작업 공간의 키, 이름, 종류, 저장소 |
| `get_project` | `project`, 선택한 Studio `run_id`, `report_date`로 현재 계획과 확정 사항, 미해결 실패 최대 20건, 일일 기록, GitHub 현황을 함께 조회 |
| `get_roadmap` | `project`, 선택한 `run_id`의 목표, 일정, 작업, 선행 관계, 우선순위, 요구사항. 기본은 공유한 최신 실행 |
| `get_github` | `project`에 연결한 공개 저장소 기본 브랜치와 최근 커밋·PR·이슈·Actions |
| `daily_report` | `project`, 선택한 `report_date`(YYYY-MM-DD). 서울 기준 그날과 겹친 실행의 현재 결과 최대 50개, 당일 이벤트 종류별 건수 |
| `compare_reports` | 두 `get_project` 응답 객체를 `left`, `right`에 전달. 달라진 영역과 지문, GitHub 수집 완전성 확인 |

두 클라이언트에서 같은 키·실행·날짜로 조회한다. 예를 들어 `get_project(project="thinklayer")` 결과의 `fingerprint`를 Studio의 같은 실행 지문과 비교한다. 조회 시각만 제외하며 자료가 바뀌면 결과도 바뀐다. `same=true`여도 `github_complete=false`이면 원격 근거를 모두 수집한 것은 아니다. 결과 비교는 구현의 품질 평가와 별개다.

## 범위

- 현재 로드맵은 공유한 Studio 계획을 읽는다. 우선순위가 높은 순, 기한이 빠른 순, 작업 번호 순으로 정렬한다. 완료되지 않은 선행 작업이 있으면 진행 가능 목록에서 제외한다. 우선순위와 기한은 사람이 Studio 계획 탭에서 수정한다.
- GitHub API는 저장소별로 정상 응답을 120초, 부분 응답과 오류를 30초까지 프로세스 안에서 재사용한다. 커밋·PR·Actions는 각각 최근 5건, 이슈는 최근 갱신된 열린 항목 20건에서 PR을 제외한 최대 5건이다. 조회 실패를 시험 통과나 빈 목록으로 판정하지 않는다.
- 지정일은 일일 보고에만 적용한다. 과거 시점의 GitHub나 계획을 복원하지 않는다. 보고는 요청 시 생성하며 예약과 인계는 Orca에서 관리한다.
- `engine`에서 PostgreSQL 시험 환경을 설정한 뒤 `uv run pytest tests/test_project_mcp.py`로 격리, 연결, stdio 대조, 부분 장애를 확인한다. 실제 고객 자료를 시험에 사용하지 않는다.
