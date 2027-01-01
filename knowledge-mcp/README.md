# Knowledge MCP

확정한 결정, 실패와 해결, 모르는 개념, 등록한 문서를 단어로 찾는다. ThinkLayer 엔진과 별도로 설치하는 읽기 전용 stdio 서버다. Studio가 꺼져 있어도 실행된다.

## 설치와 연결

1. 저장소 루트에서 `uv tool install ./knowledge-mcp`를 실행한다.
2. [엔진](../engine/README.md)에서 `thinklayer db migrate`로 0010까지 적용한다.
3. MCP 클라이언트에 명령 `knowledge-mcp`를 등록한다. `THINKLAYER_AGENT_URL`과 `THINKLAYER_WORKSPACE`는 ThinkLayer MCP와 같은 값을 쓴다. 관리자 주소는 거부한다.
4. Studio의 **MCP → 문서 폴더 등록**에서 읽을 폴더를 고른다. 등록한 폴더의 내용은 같은 작업 공간의 에이전트가 읽는다.

## 도구

| 도구 | 결과 |
|---|---|
| `search_knowledge` | 기록과 문서를 함께 검색. 모든 단어가 맞은 결과가 없으면 `match=partial`로 일부만 맞은 결과를 준다 |
| `read_document` | 검색에 나온 문서를 2만 자씩 읽기 |
| `list_sources` | 등록한 폴더, 문서 수, 읽을 수 있는지 |
| `learning_topics` | 모르는 것으로 기록한 개념과 관련 문서. 문서가 없으면 학습할 주제 |

## 범위

- `.md`, `.txt`만 읽는다. 폴더마다 5,000개, 파일마다 1MB까지다. 숨김 폴더, `node_modules`, 폴더 밖을 가리키는 링크는 제외한다.
- 읽지 못한 폴더와 파일은 `unavailable`에 나온다.
- 의미 검색은 기록이 쌓인 뒤 정하기로 한 결정에 따라 넣지 않았다.
- Curio는 API에 로그인이 필요해 연결하지 않았다. 문서를 이 PC에 내려받아 폴더로 등록하면 찾을 수 있다.
