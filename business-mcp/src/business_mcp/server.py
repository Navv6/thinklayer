"""Business MCP over stdio."""
from . import __version__
from .base import call, serve
from .service import Business


def register(server, s):
    @server.tool()
    def list_engagements(active: bool = False) -> str:
        """공유한 외주의 단계, 마감, 목표와 실제 직접시간, 결정 전 변경. active면 끝난 것을 뺀다."""
        return call(s.engagements, active)

    @server.tool()
    def get_engagement(run_id: int) -> str:
        """외주 하나의 범위, 변경 요청, 납품 이력, 시간과 확인할 점. 금액은 사람이 공유한 경우에만 나온다."""
        return call(s.engagement, run_id)

    @server.tool()
    def engagement_history() -> str:
        """끝난 외주의 수주 결과와 이유, 예상 대비 실제 시간, 시간당 금액. 실제와 모의를 나눈다."""
        return call(s.history)


def main():
    serve("business", __version__, "외주 현황을 읽는다. 모의 외주를 실제 실적으로 말하지 않는다. 견적 확정, 발송, 계약은 사람이 한다.",
          Business, register)


if __name__ == "__main__":
    main()
