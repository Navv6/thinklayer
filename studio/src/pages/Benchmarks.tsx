import { Download } from 'lucide-react'
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { useApi } from '../api'
import { ENV, hrs, signedHrs, STATUS, won } from '../format'
import type { Brief, Grade, Metrics, Saving } from '../types'
import { Empty, Loaded, Panel } from '../ui'

type Row = Brief & { metrics: Metrics; evaluation: Grade | null; attempts: number; virtual_on_time: boolean | null; actual_on_time: boolean | null; saving?: Saving; differences?: string[] }
const yes = (v: boolean | null) => (v == null ? '해당 없음' : v ? '지킴' : '늦음')

export default function Benchmarks() {
  const [q, setQ] = useSearchParams()
  const ids = q.get('ids') ?? ''
  const state = useApi<{ choices: Brief[]; rows: Row[] }>(`/benchmarks?ids=${ids}`)
  const [pick, setPick] = useState<number[]>(() => ids.split(',').filter(Boolean).map(Number))
  return (
    <>
      <div className="head"><h1>실행 비교</h1>{ids && <a className="btn" href={`/api/benchmarks.csv?ids=${ids}`}><Download size={17} />CSV</a>}</div>
      <Loaded state={state}>{(d) => (
        <>
          {d.rows.length > 0 && <Panel><p className="sub">첫 번째 실행이 기준입니다. 한 번씩만 진행한 결과라 조건의 효과로 단정할 수 없습니다.</p><div className="scroll" tabIndex={0} aria-label="비교표"><table><thead><tr><th>항목</th>{d.rows.map((r, i) => <th key={r.id} style={{ minWidth: 170 }}><Link to={`/projects/${r.project_id}?run=${r.id}`} style={{ color: 'var(--ink)' }}>{r.project_title}</Link><br />{r.label}{i === 0 && ', 기준'}</th>)}</tr></thead><tbody>
            {([['환경', (r) => ENV[r.env]], ['상태', (r) => STATUS[r.status]], ['직접 작업', (r) => hrs(r.metrics.direct_hours)],
              ['절감 시간', (r) => !r.saving ? '기준' : r.saving.hours == null ? <>미산정<br /><small>{r.saving.reason}</small></> : signedHrs(r.saving.hours).replace('+', '')],
              ['에이전트 실행', (r) => hrs(r.metrics.agent_hours)], ['비용', (r) => r.metrics.cost_count ? <>{won(r.metrics.cost_actual + r.metrics.cost_estimate)}<br /><small>추정 {won(r.metrics.cost_estimate)}, 미확인 {r.metrics.cost_unknown}건</small></> : '기록 없음'],
              ['개입', (r) => `승인 ${r.metrics.interventions.approval}, 질문 ${r.metrics.interventions.question}, 복구 ${r.metrics.interventions.recovery}`], ['본업 중 개입', (r) => `${r.metrics.work_touches}회, ${r.metrics.work_minutes}분`],
              ['필수 검증', (r) => `${r.metrics.checks_passed} / ${r.metrics.checks_total}`], ['자동 채점', (r) => r.evaluation ? `${r.evaluation.passed ? '통과' : '실패'}, ${r.attempts}번째` : '없음'], ['가상 납기', (r) => yes(r.virtual_on_time)], ['실제 마감', (r) => yes(r.actual_on_time)],
              ['기준과 다른 조건', (r) => r.differences?.length ? r.differences.join(', ') : r.saving ? '기록된 차이 없음' : '기준']] as [string, (r: Row) => React.ReactNode][]).map(([n, f]) => <tr key={n}><td className="mute">{n}</td>{d.rows.map((r) => <td key={r.id}>{f(r)}</td>)}</tr>)}</tbody></table></div></Panel>}
          <Panel title="비교할 실행" aside={<button className="btn primary small" disabled={pick.length < 2 || pick.length > 3} onClick={() => setQ({ ids: pick.join(',') })}>고른 {pick.length}개 비교</button>}>
            {d.choices.length ? <><p className="sub">먼저 고른 실행이 기준이 됩니다. 2~3개를 고르세요.</p><div className="list">{d.choices.map((r) => <label key={r.id}><input type="checkbox" checked={pick.includes(r.id)} disabled={!pick.includes(r.id) && pick.length >= 3} onChange={(e) => setPick(e.target.checked ? [...pick, r.id] : pick.filter((x) => x !== r.id))} /><span className="grow"><b>{r.project_title}</b><small>{r.label}, {ENV[r.env]}, {STATUS[r.status]}</small></span>{pick[0] === r.id && <small>기준</small>}</label>)}</div></> : <Empty>착수한 실행이 생기면 여기서 비교합니다.</Empty>}</Panel>
        </>)}</Loaded>
    </>
  )
}
