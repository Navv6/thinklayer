import { Link, useSearchParams } from 'react-router'
import { useApi } from '../api'
import { HoursChart } from '../charts'
import { CATEGORY, COST, hrs, STATUS, won, ymd } from '../format'
import { useSession } from '../shell'
import type { Brief, Virtual } from '../types'
import { Bar, Empty, FormButton, Loaded, Panel, post, Segmented } from '../ui'
import { RateFacts } from './Home'
import { costFields } from './tabs'

interface Data {
  weeks: { start: string; end: string; direct: number; agent: number; cost: number }[]; categories: Record<string, number>; costs: { category: string; actual: number; estimate: number; unknown: number }[]; virtual: Virtual | null
  runs: (Brief & { direct_hours: number; hourly_krw: number | null; cost_actual: number; cost_estimate: number; cost_unknown: number; cost_count: number; interventions: Record<string, number>; work_minutes: number })[]
}
export default function Analytics() {
  const { settings, has_demo } = useSession()
  const [q, setQ] = useSearchParams()
  const month = q.get('month') ?? ymd().slice(0, 7)
  const show = q.get('show') ?? 'real'
  const state = useApi<Data>(`/analytics?month=${month}&show=${show}`)
  const set = (k: string, v: string) => setQ((p) => { p.set(k, v); return p }, { replace: true })
  const filters: [string, string][] = [['real', '전체'], ...(settings.simulation_enabled ? [['internal', '일반'], ['simulation', '모의 외주']] as [string, string][] : []), ...(has_demo ? [['demo', '데모']] as [string, string][] : [])]
  return (
    <>
      <div className="head"><h1>분석</h1>{filters.length > 1 && <Segmented label="종류" value={show} options={filters} onChange={(v) => set('show', v)} />}<input className="w" type="month" aria-label="월" value={month} onChange={(e) => e.target.value && set('month', e.target.value)} />
        <Link className="btn" to="/benchmarks">실행 비교</Link></div>
      <Loaded state={state}>{(d) => { const total = Object.values(d.categories).reduce((a, b) => a + b, 0); const max = Math.max(...Object.values(d.categories), 0); return (
        <div className="cols2">
          <div className="stack c8">
            <Panel title="주별 작업 시간">{d.weeks.some((w) => w.direct || w.agent) ? <HoursChart rows={d.weeks.map((w) => ({ label: `${Number(w.start.slice(8))}일~`, title: `${Number(w.start.slice(5, 7))}월 ${Number(w.start.slice(8))}일~${Number(w.end.slice(8))}일`, direct: w.direct, agent: w.agent }))} /> : <Empty>이 달에 기록한 시간이 없습니다.</Empty>}</Panel>
            <Panel title="이 달에 끝난 실행">{d.runs.length ? <table className="cards"><thead><tr><th>프로젝트</th><th>결과</th><th className="n">직접 / 목표</th><th className="n">시간당 매출</th><th className="n">비용</th><th className="n">개입</th></tr></thead><tbody>{d.runs.map((r) => (
              <tr key={r.id}><td><Link to={`/projects/${r.project_id}?run=${r.id}&tab=profit`}>{r.project_title}</Link><br /><small>{r.label}{r.close_reason && `: ${r.close_reason}`}</small></td><td data-l="결과">{STATUS[r.status]}</td><td className="n" data-l="직접 / 목표">{hrs(r.direct_hours)} / {hrs(r.target_hours)}</td><td className="n" data-l="시간당 매출">{r.hourly_krw ? won(r.hourly_krw) : '미산정'}</td>
                <td className="n" data-l="비용">{r.cost_count ? won(r.cost_actual + r.cost_estimate) : '기록 없음'}{r.cost_unknown > 0 && <><br /><small>미확인 {r.cost_unknown}건</small></>}</td><td className="n" data-l="개입">{Object.values(r.interventions).reduce((a, b) => a + b, 0)}회<br /><small>본업 중 {r.work_minutes}분</small></td></tr>))}</tbody></table> : <Empty>이 달에 끝난 실행이 없습니다.</Empty>}</Panel>
          </div>
          <div className="stack c4">
            {d.virtual && <Panel title="가상 매출"><p><b style={{ fontSize: 22 }}>{won(d.virtual.amount_krw)}</b> <small>인수 {d.virtual.count}건, 실제 매출이 아님</small></p><RateFacts v={d.virtual} /></Panel>}
            <Panel title={`직접시간 ${hrs(total)}`}>{total ? <div className="stack" style={{ gap: 10 }}>{Object.entries(d.categories).sort((a, b) => b[1] - a[1]).map(([k, v]) => <div key={k} className="tight" style={{ gap: 4 }}><div className="row" style={{ justifyContent: 'space-between' }}><span>{CATEGORY[k]}</span><span className="num">{hrs(v)}</span></div><Bar value={v} max={max} label={`${CATEGORY[k]} ${hrs(v)}`} /></div>)}</div> : <Empty>기록이 없습니다.</Empty>}</Panel>
            <Panel title="비용" aside={show === 'real' && <FormButton className="btn small" label="공통 비용 추가" title="공통 비용 추가" fields={() => costFields()} onSubmit={post('/costs')}><p className="sub">한 프로젝트에 속하지 않는 구독료나 서버 비용을 적습니다.</p></FormButton>}><div className="scroll"><table><thead><tr><th>종류</th><th className="n">실제</th><th className="n">추정</th><th className="n">미확인</th></tr></thead><tbody>{d.costs.map((c) => <tr key={c.category}><td>{COST[c.category]}</td><td className="n">{won(c.actual)}</td><td className="n">{won(c.estimate)}</td><td className="n">{c.unknown}건</td></tr>)}</tbody></table></div></Panel>
          </div>
        </div>) }}</Loaded>
    </>
  )
}
