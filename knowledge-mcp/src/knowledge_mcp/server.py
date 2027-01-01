"""Knowledge MCP over stdio."""
from . import __version__
from .base import call, serve
from .service import Knowledge


def register(server, s):
    @server.tool()
    def search_knowledge(query: str, types: list[str] | None = None, project: str | None = None, limit: int = 10) -> str:
        """확정한 결정, 실패와 해결, 모르는 개념, 등록한 문서를 단어로 찾는다.
        types는 document, decision, failure, knowledge_gap. project는 기록만 좁힌다. match가 partial이면 일부 단어만 맞은 결과다."""
        return call(s.search, query, types, project, limit)

    @server.tool()
    def read_document(source: str, path: str, offset: int = 0) -> str:
        """search_knowledge가 알려 준 문서를 읽는다. 길면 next_offset으로 이어 읽는다."""
        return call(s.document, source, path, offset)

    @server.tool()
    def list_sources() -> str:
        """등록한 문서 폴더, 문서 수, 읽을 수 있는지와 출처."""
        return call(s.sources)

    @server.tool()
    def learning_topics(project: str | None = None) -> str:
        """개발 중 모르는 것으로 기록한 개념 최대 30개와 관련 문서. 문서가 비면 새로 학습할 주제다."""
        return call(s.topics, project)


def main():
    serve("knowledge", __version__, "과거 해결과 문서를 먼저 찾고 다시 쓴다. 답에는 출처 경로나 기록 번호를 남긴다.", Knowledge, register)


if __name__ == "__main__":
    main()
