import type { Detail } from '../types'
import { dayTime } from '../format'
import { Act, Chip, FormButton } from '../ui'
import { send } from '../api'

const states = {
  off: '꺼짐', waiting: '결과 대기', pending: '검토 대기', running: '대조 중',
  ready: '검토 완료', insufficient: '자료 부족', error: '검토 실패',
}
const labels = { match: '일치', partial: '부분 일치', different: '불일치', missing: '미구현', unknown: '판단 보류' }

export function AutoReview({ d, plan }: { d: Detail; plan: NonNullable<Detail['plan']> }) {
  const { ai } = plan
  const set = (enabled: boolean) => send('POST', '/runs/' + d.run.id + '/plan/ai', { enabled })
  const m = d.metrics
  const off = ai.status === 'off'
  const findings = ai.findings ?? []
  const matched = findings.filter(f => f.verdict === 'match').length
  const unknown = findings.filter(f => f.verdict === 'unknown').length
  const names = new Map(plan.tasks.map(t => [t.id, t.title]))
  const sources = new Map<string, string>()
  for (const a of d.artifacts) sources.set('artifact:' + a.id, '산출물 v' + a.version + ' ' + a.name)
  for (const t of d.tests) sources.set('test:' + t.id, '시험 · ' + t.title)
  const local = ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname)
  return <section className="auto-review" aria-label="AI 자동 검토">
    <div className="row">
      <h3>AI 자동 검토</h3>
      <Chip tone={ai.status === 'error' ? 'warn' : off ? 'mute' : 'info'}>{states[ai.status]}</Chip>
      {local && d.can_review_plan && off && <FormButton label="자동 검토 켜기" title="Claude로 자동 검토" className="btn small"
        fields={[]} submit="이 실행에서 켜기" onSubmit={() => set(true)}>
        <p>Studio가 실행 중이면 결과가 생기거나 변경될 때 이 PC의 Claude Code로 검토합니다. 계정 사용량이 발생합니다.</p>
        <p>최초 계획, 현재 작업, 연결한 실행 요약과 검증 기록, 시험 결과, 산출물 내용(파일당 최대 6천 자)이 Claude에 전송됩니다. 고객 정보나 민감한 자료가 없는지 먼저 확인하세요.</p>
      </FormButton>}
      {local && !off && <Act className="btn small" run={() => set(false)}>자동 검토 끄기</Act>}
      {local && ai.status === 'error' && d.can_review_plan && <Act className="btn small" run={() => set(true)}>다시 시도</Act>}
    </div>
    <p>사람 개입 기록 {d.interventions.length}건 · {m.intervention_minutes}분
      {' · '}승인 {m.interventions.approval} / 질문 {m.interventions.question} / 복구 {m.interventions.recovery}</p>
    <p className="sub">필수 시험 {m.checks_passed} / {m.checks_total} 통과 · 개발 탭에 기록한 개입만 집계합니다.</p>
    {off && <p className="sub">PC에서 켜면 최초 작업별로 산출물과 시험 근거를 대조합니다. AI는 작업을 완료하거나 승인하지 않습니다.</p>}
    {ai.status === 'waiting' && <p>산출물, 시험 결과, 연결된 실행 종료 또는 작업 완료를 기다립니다.</p>}
    {ai.status === 'insufficient' && <p>작업 상태만으로 판정할 수 없습니다. 산출물이나 시험 결과가 등록되면 다시 검토합니다.</p>}
    {ai.error && <p role="alert">{ai.error}</p>}
    {ai.status === 'ready' && <>
      <div className="row">
        <b>AI 일치 {matched} / {plan.tasks.length}</b>
        <Chip tone="warn">차이 {findings.length - matched - unknown}</Chip>
        <Chip tone="mute">판단 보류 {unknown}</Chip>
        {ai.at && <small>Claude · {dayTime(ai.at)}</small>}
      </div>
      {m.checks_passed < m.checks_total && <p className="notice">통과하지 않은 필수 시험이 있습니다.</p>}
      <p>{ai.summary}</p>
      {findings.map(f => <details key={f.task} open={f.verdict !== 'match'}>
        <summary>{labels[f.verdict]} · {names.get(f.task)}</summary>
        <p>{f.reason}</p>
        <small>{f.sources.map(k => sources.get(k) ?? k.replace('attempt:', '실행 #')).join(' · ') || '인용 근거 없음'}</small>
        {plan.reviews[f.task] && plan.reviews[f.task].verdict !== f.verdict && <p>사람 검토와 판정이 다릅니다.</p>}
      </details>)}
    </>}
  </section>
}
