# ThinkLayer 저장소 작업

현재 구현은 `engine/`과 그 화면인 `studio/`다. 작업 전에 [엔진 안내](engine/README.md)를 읽는다. Claude Code와 Codex는 같은 규칙을 따른다.

- 방향은 [기획](docs/thinklayer/01-PLAN.md), 구조는 [설계](docs/thinklayer/02-DESIGN.md), 연결은 [Orca 안내](docs/thinklayer/03-ORCA.md), 업무 화면은 [Studio 문서](docs/thinklayer/05-STUDIO.md), 남은 확인은 [검증 현황](docs/thinklayer/04-REVIEW.md)을 본다. 내용이 다르면 사용자의 최신 지시, `engine/`의 코드 순으로 우선하고 문서를 함께 고친다.
- 작업 배정, 에이전트 간 인계, 예약 실행은 Orca 기능을 쓴다. ThinkLayer에 다시 만들지 않는다.
- 데이터베이스는 PostgreSQL이다. 이미 적용된 마이그레이션은 고치지 않고 `engine/src/thinklayer/migrations/`에 다음 번호로 추가한다.
- 에이전트 계정에 승인, 확정, 이력 수정·삭제 권한을 주지 않는다. 새 테이블에는 작업 공간 격리(행 수준 보안)와 그 시험을 함께 넣는다.
- 변경 후 `engine/README.md`의 시험을 실제 PostgreSQL에서 실행한다. 실행하지 않은 검증과 사용자 승인을 사실로 표시하지 않는다.
- 방향과 우선순위는 사용자가 정한다. 요청받은 범위만 구현하고, 같은 파일은 한 에이전트만 수정한다.
- `skills/thinklayer/SKILL.md`는 아이디어 인터뷰를 위한 제품 자산이다. 저장소 구현 요청에는 인터뷰를 시작하지 않는다.
- 이 저장소는 공개되어 있다. 실제 대화, 고객 자료, 개인 재정 정보, 로컬 보고서와 인증 정보는 커밋하지 않는다.

ThinkLayer MCP가 연결되어 있으면 작업을 시작할 때 `get_context`를 부르고, 실패와 검증을 기록하고, 끝낼 때 `finish_run`으로 다음 할 일을 남긴다. 연결되어 있지 않으면 그 사실을 알리고 작업을 계속한다.
