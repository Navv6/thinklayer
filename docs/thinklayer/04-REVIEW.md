# ThinkLayer 개발 전 검토와 M1 검증 기준

2026-12-31 · [기준 커밋 37e1b95](https://github.com/Navv6/thinklayer/commit/37e1b95f5523e3ff594da538ba74175e45e29cac) · [공통 작업지시서](03-ORCA.md)

## 1. 현재 상태에서 확인한 것

[기획 스킬](../../skills/thinklayer/SKILL.md)은 확정한 정보를 보존하도록 지시한다. [프로젝트 스키마](../../schemas/project-state.schema.json)는 한 파일의 형태를 검사한다. 이전 버전, 변경 권한, 실행한 사용자 검토를 확인하는 코드가 필요하다. 예를 들어 `user_confirmed: true`를 유지한 채 내용만 바꿔도 기존 스키마에는 맞는다.

[Pack](../../packs/vibe-coding/pack.yaml)의 필수 슬롯은 인터뷰 진행 기준이다. [운동 기록 예제](../../examples/workout-tracker/state.json)는 성공 지표가 MISSING이며 친구 공유 기능은 가정이다. 이런 중간 상태를 불러올 수 있어야 한다. [예제 PRD](../../examples/workout-tracker/prd.md)에서 제외한 기능을 확정 범위에 자동 추가하지 않는다.

## 2. 기존 동작 재현

저장소 루트에서 Python과 jsonschema 4.26.0으로 확인한 기준선이다. 원본 파일이나 로컬 DB를 변경하지 않는다. 향후 스키마가 바뀌면 위 커밋의 별도 복사본으로 비교한다.

```python
from copy import deepcopy
from pathlib import Path
import json
from jsonschema import Draft202012Validator

def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))

schema = read("schemas/project-state.schema.json")
state = read("examples/workout-tracker/state.json")
Draft202012Validator.check_schema(schema)
validator = Draft202012Validator(schema)
cases = {"original": state}
for name in ("confirmed", "duplicate", "dangling", "blank"):
    cases[name] = deepcopy(state)
cases["confirmed"]["slots"]["idea"]["value"] = "changed"
cases["duplicate"]["nodes"].append(deepcopy(state["nodes"][0]))
cases["dangling"]["relations"][0]["to"] = "absent"
cases["blank"]["gaps"][0]["source"] = "   "
for name, data in cases.items():
    print(name, validator.is_valid(data))
```

| 입력 | 기존 형식 검사 실측 | M1에서 요구하는 동작 |
|---|---|---|
| original | True | 정상 가져오기. 재실행 시 같은 상태로 유지 |
| confirmed | True | original이 저장된 상태에서 승인 없는 변경 거부 |
| duplicate | True | 중복된 노드 ID와 위치 표시 |
| dangling | True | 누락된 참조 대상과 관계 위치 표시. from도 별도 검사 |
| blank | True | 공백을 제거한 뒤 빈 출처 거부 |

이는 네 가지 오류를 의도적으로 넣은 작은 재현 세트다. 실제 오류율 측정치는 아니다. 확정값 보호는 이전 상태가 있는 변경 테스트로 검증해야 하며, 독립 파일 검증만으로 통과 처리하지 않는다.

## 3. M1 입출력 계약

아래 명령은 제안하는 인터페이스다. 현재 저장소에 설치된 실행 파일은 없다. 구현자가 실제 설치 및 실행 명령을 확정해 문서화한다.

| 명령 | 입력 | 성공 시 | 실패 시 |
|---|---|---|---|
| project init | 명시적 프로젝트 ID, 저장소 식별자, 비공개 저장 위치 | 초기 상태와 비공개 사례 초안. 같은 대상 재실행은 기존 ID 반환 | 같은 ID에 다른 저장소를 연결하면 충돌 |
| state validate | 예제 또는 후보 경로, 선택적 기준 revision | 형식·참조 검사 결과와 이전 상태 비교 여부. 쓰기 없음 | 코드와 필드 경로, 수정할 이유. 원문 전체 출력 금지 |
| state import | 프로젝트 ID, 경로, 예상 revision, 필요 시 승인 참조 | 최초 등록 또는 변경 버전과 근거 기록 | 기존 확정본 보존. 승인 대기와 잘못된 입력을 구분 |
| case render | 프로젝트 ID, 기준 이벤트, 비공개 출력 위치 | 근거가 연결된 사례 Markdown. 같은 입력에서 같은 본문 | 근거 누락은 미검증으로 표시. 다른 고객의 자료 참조는 차단 |

- 운동 기록 예제는 별도 임시 프로젝트에 가져온다. ThinkLayer 자체의 사례는 실제 개발 기록으로 생성한다.
- 검증 실패, 오래된 revision, 승인 누락은 명령 실패로 구분하고 자동화에서 식별 가능한 오류 코드를 반환한다.
- 추가 시험에는 확정 슬롯 삭제·해제, 확정 노드 ID 변경, 배열 순서만 바꾼 정상 입력, 두 세션의 동시 갱신, 저장 도중 중단, 승인된 변경과 승인 재사용을 넣는다.
- 승인 인터페이스가 없는 시점에는 사용자 확정 변경을 보류하고 테스트 어댑터로 정상 승인 경로를 검증한다. 입력 파일의 불리언 하나로 실제 승인 기능을 대체하지 않는다.

## 4. 빠뜨리기 쉬운 운영 조건

| 시점 | 실패 가능성 | 검증할 결과 |
|---|---|---|
| M1 | 스킬의 인터뷰 규칙을 저장소 구현에 적용 | 개발 작업과 인터뷰 동작 분리, 예제 호환 |
| M2 | 사용량 소진과 문맥 부족을 같은 오류로 처리 | 원인별 복구, 양방향 인계, 같은 작업의 중복 쓰기 0건 |
| M2 | 미추적 파일 누락 또는 인계 중 새 요구 도착 | 파일과 새 지시 모두 확인한 뒤 재개 |
| M3 | 반려본이 최신이라 정상 화면을 덮어씀 | A→B 반려→A 기반 C 파생 관계와 승인 이력을 분리 |
| M3 | 이미지 외관만 확인하고 버튼 가림을 놓침 | 실제 클릭·키보드 테스트가 B에서 실패하고 C에서 통과 |
| M4 | 과거 실패를 성공 사례로 추천하거나 다른 고객에게 노출 | 권한 선필터, 근거 및 반려 이유 표시, 철회 후 재검색 검증 |
| M5 | 재부팅·수동 중지 후 작업이 임의 재개됨 | 취소 유지, 중복 효과 차단, 마지막 상태까지 보고 |

## 5. 첫 포트폴리오 기록의 출발점

**문제** — 서로 다른 에이전트가 파일을 이어서 수정할 때 확정된 기획이 그대로 보존되는지 확인할 수단이 부족했다.

**기준 근거** — 위 커밋의 스키마와 예제에서 정상 입력과 변형 입력 네 건 모두 형식 검사를 통과했다. 기존 인터뷰 지침과 실행 시점의 상태 검증 사이에 차이가 있었다.

**설계 결정** — v0.1 문서 호환을 유지하고 입력 구조, 참조 관계, 이전 확정본과의 차이를 별도로 검사한다. 프로젝트 책임자가 요구한 대화 연속성, 야간 작업 검토, 시각적 회귀 기록을 이후 단계의 검증 항목으로 정했다.

**구현 후 채울 항목** — 실제 구현자와 검토자, 변경 커밋, 재실행 로그, 네 오류군별 전후 결과, 한계와 다음 실험. M1 완료 전에는 검증 개선이나 작업 시간 단축을 성과로 주장하지 않는다. 내부 기록과 별도로 공개할 문장은 사용자가 결정한다.
