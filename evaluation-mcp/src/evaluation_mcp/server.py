"""Evaluation MCP over stdio."""
from . import __version__
from .base import call, serve
from .service import Evaluation, check_response


def register(server, s):
    @server.tool()
    def evaluate_run(project: str, run_id: int) -> str:
        """ThinkLayer 실행의 성공 근거를 점검한다. cross_verified, self_verified, insufficient, failed 중 하나와 이유."""
        return call(s.run, project, run_id)

    @server.tool()
    def get_quality(project: str, run_id: int | None = None) -> str:
        """공유한 Studio 실행(기본 최신)의 요구사항별 시험 결과, 빠진 시험, 사람과 AI의 계획 대조. 공유 전이면 null."""
        return call(s.quality, project, run_id)

    @server.tool()
    def agent_performance(project: str | None = None, days: int = 30) -> str:
        """에이전트별 실행 결과, 실패, 교차 검증, 소요 시간 집계. 작업 난도는 반영하지 않는다."""
        return call(s.agents, project, days)

    @server.tool(name="check_response")
    def check(response: str, context: str, must_include: list[str] | None = None,
              must_not_include: list[str] | None = None) -> str:
        """AI 응답을 근거 자료와 대조해 자료에 없는 숫자, 빠진 표현, 금지한 표현을 찾는다."""
        return call(check_response, response, context, must_include or [], must_not_include or [])


def main():
    serve("evaluation", __version__, "실행과 결과물의 근거를 점검한다. 시험은 직접 실행하고 결과는 ThinkLayer에 기록한다.",
          Evaluation, register)


if __name__ == "__main__":
    main()
