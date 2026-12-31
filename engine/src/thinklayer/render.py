"""휴대폰에서도 읽을 수 있는 짧은 Markdown 요약."""


def context_markdown(ctx: dict) -> str:
    out = [f"# {ctx['project']['name']}"]
    if ctx["task_ref"]:
        out.append(f"작업: {ctx['task_ref']}")

    def section(title, rows, line, empty="없음"):
        out.append(f"\n## {title}")
        out.extend([line(r) for r in rows] or [empty])

    section("결정이 필요한 제안", ctx["pending"], lambda r:
            f"- **{r['key']} v{r['revision']}** ({'폐기' if r['action'] == 'retire' else r['kind']}) {r['title']}\n"
            f"  - 내용: {r['content']}\n  - 이유: {r['rationale'] or '기록 없음'}\n"
            f"  - 현재 확정: {'v' + str(r['confirmed_revision']) if r['confirmed_revision'] else '없음'}")
    if ctx["rejected"]:
        section("돌려보낸 제안", ctx["rejected"], lambda r:
                f"- **{r['key']} v{r['revision']}** {r['title']}: {r['reason'] or '이유 기록 없음'}")
    section(f"해결되지 않은 실패 ({ctx['unresolved_total']}건)", ctx["unresolved_failures"], lambda r:
            f"- **#{r['id']}** {r['title']} — {'수정함, 검증 전' if r['state'] == 'fix_unverified' else '미해결'}")
    section("최근 실행", ctx["runs"], lambda r:
            f"- **#{r['id']}** [{r['status']}] {r['goal']} ({r['actor']})"
            + (f"\n  - 결과: {r['summary']}" if r["summary"] else "")
            + (f"\n  - 다음: {r['next_step']}" if r["next_step"] else ""))
    section("확정된 내용", ctx["confirmed"], lambda r: f"- **{r['key']} v{r['revision']}** ({r['kind']}) {r['title']}: {r['content']}"
            + (f"\n  - 이유: {r['rationale']}" if r["rationale"] else ""))
    section("해결한 실패", ctx["resolved_failures"], lambda r:
            f"- **#{r['id']}** {r['title']}" + (f" → {r['fix_title']}" if r["fix_title"] else ""))
    return "\n".join(out) + "\n"
