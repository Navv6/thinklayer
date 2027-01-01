import { dayTime, TASK } from '../format'
import type { Detail } from '../types'
import { Chip, FormButton, Panel, post } from '../ui'
import './plan.css'
import { AutoReview } from './AutoReview'

const verdicts = { match: '일치', partial: '부분 일치', different: '불일치', missing: '미구현' }
const hours = (n: number) => n.toLocaleString('ko-KR', { maximumFractionDigits: 2 }) + '시간'

function Duration({ label, expected, actual }: { label: string; expected: number | null; actual: number | null }) {
  const gap = actual == null || expected == null ? null : Math.round((actual - expected) * 100) / 100
  return <div className="plan-duration">
    <b>{label}</b>
    <span>예상 {expected == null ? '미정' : hours(expected)}</span>
    <span>실제 {actual == null ? '기록 없음' : hours(actual)}</span>
    <Chip tone={gap == null ? 'mute' : gap > 0 ? 'warn' : 'info'}>
      {gap == null ? '비교 대기' : gap === 0 ? '예상과 동일' : hours(Math.abs(gap)) + (gap > 0 ? ' 초과' : ' 적게 사용')}
      {gap !== null && expected != null && expected > 0 && gap !== 0 && ' (' + Math.abs(gap / expected * 100).toFixed(1) + '%)'}
    </Chip>
  </div>
}

export function PlanComparison({ d }: { d: Detail }) {
  const { plan, run, tasks, metrics } = d
  const path = '/runs/' + run.id + '/plan'
  if (!plan) {
    const complete = tasks.length > 0 && tasks.every(t => t.est_hours != null)
    const total = complete ? Number(tasks.reduce((n, t) => n + Number(t.est_hours), 0).toFixed(2)) : run.target_hours
    return <Panel title="계획과 결과 비교">
      {d.readonly ? <p className="sub">저장한 최초 계획이 없습니다.</p> : <>
        <p className="sub">작업을 정리한 뒤 구현 전에 기준을 저장하세요. 이후 변경하거나 추가한 작업과 실제 소요 시간을 비교할 수 있습니다.</p>
        <FormButton label="최초 계획 저장" title="최초 계획 저장" disabled={!tasks.length} onSubmit={post(path)} fields={[
          { name: 'direct', label: '예상 직접시간', type: 'number', value: total, hint: complete ? '작업별 예상 시간 합계' : '작업별 예상이 빠져 실행 목표를 사용합니다.' },
          { name: 'elapsed', label: '예상 경과시간', type: 'number', hint: '대기 포함, 시작부터 종료까지' },
        ]}>
          <p>현재 목표와 작업 {tasks.length}개, 연결한 요구사항과 인수 기준을 한 번만 저장합니다. 기존 실행도 지금 보이는 내용을 기준으로 삼습니다.</p>
        </FormButton>
      </>}
    </Panel>
  }
  const ids = new Set(plan.tasks.map(t => t.id))
  const extra = tasks.filter(t => !ids.has(t.id))
  const artifacts = new Map(d.artifacts.map(a => [a.id, a]))
  const latest = new Map<string, number>()
  for (const a of d.artifacts) latest.set(a.name, Math.max(a.version, latest.get(a.name) ?? 0))
  const outdated = new Set(plan.tasks.filter(t => {
    const id = plan.reviews[t.id]?.artifact_id
    const a = id && artifacts.get(id)
    return a && latest.get(a.name) !== a.version
  }).map(t => t.id))
  const matches = plan.tasks.filter(t => !outdated.has(t.id) && plan.reviews[t.id]?.verdict === 'match').length
  const pending = plan.tasks.filter(t => !plan.reviews[t.id]).length
  const currentTasks = new Map(tasks.map(t => [t.id, t]))
  return <Panel title="계획과 결과 비교" className="plan-review">
    <p className="sub">{dayTime(plan.saved_at)} 저장 · 최초 작업 {ids.size}개{!run.ended_at && ' · 진행 중 누적값'}</p>
    {plan.goal && <p>최초 목표 · {plan.goal}</p>}
    {plan.goal !== run.goal && <p>현재 목표 · {run.goal || '없음'}</p>}
    <Duration label="직접시간" expected={plan.direct} actual={d.times.length ? metrics.direct_hours : null} />
    <Duration label="경과시간" expected={plan.elapsed} actual={metrics.elapsed_hours} />
    <p className="sub">직접시간은 실행에 기록한 사람의 작업 시간입니다. 경과시간은 실행 시작부터 대기까지 포함합니다.</p>
    <AutoReview d={d} plan={plan} />
    <div className="row">
      <b>사람 검토</b>
      <b>산출물 일치 {matches} / {ids.size}</b>
      <Chip tone="mute">미검토 {pending}</Chip>
      <Chip tone="warn">차이 {ids.size - matches - pending - outdated.size}</Chip>
      {outdated.size > 0 && <Chip tone="warn">재검토 {outdated.size}</Chip>}
      <Chip tone="info">추가 작업 {extra.length}</Chip>
    </div>
    <div className="list">{plan.tasks.map(t => {
      const current = currentTasks.get(t.id)
      const r = plan.reviews[t.id]
      const artifact = r?.artifact_id ? artifacts.get(r.artifact_id) : null
      const stale = outdated.has(t.id)
      return <div key={t.id}>
        <div className="grow">
          <b>{t.title}</b>
          {t.requirement && <small>요구사항 · {t.requirement} {t.body}</small>}
          {t.acceptance && <small>인수 기준 · {t.acceptance}</small>}
          <small>현재 · {current ? (current.title === t.title ? '' : current.title + ' · ') + TASK[current.status] : '작업 없음'}</small>
          {current && t.est_hours !== current.est_hours && <small>예상 변경 · {t.est_hours ?? '미정'} → {current.est_hours ?? '미정'} (시간)</small>}
          {r && <p>{r.evidence} <small>{dayTime(r.at)} 검토 · {verdicts[r.verdict]}</small></p>}
          {stale && <small>같은 이름의 새 산출물이 있습니다. 최신 버전을 확인하세요.</small>}
          {artifact && <small>v{artifact.version} {artifact.name} · {artifact.reference ?? <a href={'/api/artifacts/' + artifact.id}>내려받기</a>}</small>}
        </div>
        <Chip tone={!r ? 'mute' : !stale && r.verdict === 'match' ? 'ok' : 'warn'}>{stale ? '재검토 필요' : r ? verdicts[r.verdict] : '미검토'}</Chip>
        {d.can_review_plan && <FormButton className="btn small" label={r ? '다시 검토' : '결과 검토'} title={t.title} onSubmit={post(path + '/' + t.id)} fields={[
          { name: 'verdict', label: '계획과 비교', type: 'select', required: true, options: { '': '선택', ...verdicts }, value: r?.verdict },
          { name: 'artifact_id', label: '등록한 산출물', type: 'select', options: [['', '직접 근거 작성'], ...d.artifacts.map(a => [String(a.id), 'v' + a.version + ' ' + a.name] as [string, string])], value: r?.artifact_id },
          { name: 'evidence', label: '실제 결과와 판단 근거', type: 'textarea', required: true, value: r?.evidence, hint: '구현 내용, 커밋, 시험 결과 또는 빠진 기능을 적으세요.' },
        ]}>{t.acceptance && <p>인수 기준 · {t.acceptance}</p>}</FormButton>}
      </div>
    })}</div>
    {extra.map(t => <p key={t.id}>추가 · {t.title} · {TASK[t.status]}</p>)}
  </Panel>
}
