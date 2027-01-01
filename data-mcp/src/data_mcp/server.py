"""Data MCP over stdio. 경로와 주소는 받지 않고 등록한 키만 받는다."""
from . import __version__
from .base import call, serve
from .service import Data


def register(server, s):
    @server.tool()
    def list_data() -> str:
        """등록한 데이터의 키, 종류, 출처와 이용 조건."""
        return call(s.sources)

    @server.tool()
    def describe_data(source: str) -> str:
        """표, 열, 행 수와 예시 3행. CSV, JSON, API의 표 이름은 data다."""
        return call(s.describe, source)

    @server.tool()
    def query_data(source: str, sql: str, limit: int = 100) -> str:
        """SQLite 문법의 SELECT 하나를 실행한다. 최대 500행, 5초. 결과의 provenance를 근거로 남긴다."""
        return call(s.query, source, sql, limit)

    @server.tool()
    def check_data_quality(source: str, table: str | None = None) -> str:
        """빈 값, 중복 행, 섞인 형식, 숫자 범위. 분석에 쓰기 전에 확인한다."""
        return call(s.quality, source, table)


def main():
    serve("data", __version__, "등록한 데이터를 읽는다. 쓰기 전에 품질을 확인하고 답에 출처와 기준 시각을 밝힌다.", Data, register)


if __name__ == "__main__":
    main()
