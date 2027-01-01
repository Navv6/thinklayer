import { AlertTriangle, ArrowRight, CalendarCheck, CircleAlert, Inbox, type LucideIcon } from 'lucide-react'
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { send, useApi } from '../api'
import { HoursChart, Spark } from '../charts'
import { AGENT_RESULT, day, hrs, minutes, signedHrs, won, ymd } from '../format'
import { StartTimer, useSession } from '../shell'
import type { AgentSession, Day, InboxItem, Point, ProjectRow, Task, Virtual } from '../types'
import { Act, Bar, Empty, FormButton, Loaded, Panel, Risk, Segmented, StatusChip } from '../ui'
import { StatusNotice } from './Status'


type Night = Pick<AgentSession, 'run_id' | 'project_id' | 'project_title' | 'result'>
interface HomeData {
  days: Point[]; direct_hours: number; agent_hours: number; saved_hours: number | null; saved_count: number; available_hours: number; available_set: boolean
  cost_actual: number; cost_estimate: number; cost_unknown: number; cost_count: number; month_cost: number; budget_krw: number | null; virtual: Virtual | null; projects: ProjectRow[]; inbox: InboxItem[]
  today: Day; tasks: (Task & { project_title: string; project_id: number })[]; blocked: (Task & { project_title: string; project_id: number })[]
  failures: { id: number; title: string; actual: string; created_at: string; run_id: number; project_id: number; project_title: string }[]; nights: Night[]; unlinked: { key: string; name: string }[]
}
const PERIOD: [string, string][] = [['week', '이번 주'], ['month', '이번 달'], ['30d', '최근 30일']]
const to = (x: { project_id: number; run_id?: number; id?: number }, tab?: string) => `/projects/${x.project_id}?run=${x.run_id ?? x.id}${tab ? `&tab=${tab}` : ''}`
export const inboxTitle = (x: InboxItem) => (x.type === 'change' ? `변경 요청: ${x.title}` : x.type === 'acceptance' ? '납품 인수 확인' : `ThinkLayer 제안: ${x.title}`)
export const inboxKey = (x: InboxItem) => (x.type === 'proposal' ? `p-${x.workspace}-${x.project}-${x.key}` : `${x.type}-${x.id}`)

const todayLine = (t: Day) => (t.free.length ? `오늘 작업 가능 ${hrs(t.hours)}, ${t.free.map(([a, b]) => `${minutes(a)}~${minutes(b)}`).join(', ')}` : t.blocks.length ? '오늘은 작업 가능한 시간이 없음' : '오늘 시간표 등록')

export default function Home() {
  const { settings, has_demo } = useSession()
  const [q, setQ] = useSearchParams()
  const show = q.get('show') ?? 'real'
  const period = q.get('period') ?? 'week'
  const state = useApi<HomeData>(`/home?show=${show}&period=${period}`)
  const set = (k: string, v: string) => setQ((p) => { p.set(k, v); return p }, { replace: true })
  const filters: [string, string][] = [['real', '전체'], ...(settings.simulation_enabled ? [['internal', '일반'], ['simulation', '모의 외주']] as [string, string][] : []), ...(has_demo ? [['demo', '데모']] as [string, string][] : [])]
  return (
    <>
      <div className="head home-head"><div className="tight"><h1>{new Intl.DateTimeFormat('ko-KR', { timeZone: 'Asia/Seoul', month: 'long', day: 'numeric', weekday: 'long' }).format(new Date())}</h1>{state.data && <Link className="today" to="/calendar">{todayLine(state.data.today)}</Link>}</div>
        {filters.length > 1 && <Segmented label="보여줄 기록" value={show} options={filters} onChange={(v) => set('show', v)} />}
        <Segmented label="기간" value={period} options={PERIOD} onChange={(v) => set('period', v)} /></div>
      {show === 'demo' && <p className="notice sim home-demo"><CircleAlert size={18} /><span><b>데모</b>　화면을 둘러보기 위한 예시입니다. 실제 통계에 더하지 않습니다.</span></p>}
      <Loaded state={state}>{(d) => <Body d={d} show={show} period={PERIOD.find((p) => p[0] === period)![1]} />}</Loaded>
      {!settings.simulation_enabled && !settings.hint_dismissed && (
        <div className="notice home-hint"><span>가상 고객과 외주 전 과정을 연습하려면 설정에서 모의 외주 실험을 켤 수 있습니다.</span>
          <Link className="btn small" to="/settings">설정 열기</Link><Act className="btn small" run={() => send('PATCH', '/settings', { hint_dismissed: true })}>닫기</Act></div>
      )}
    </>
  )
}

type Row = { key: string; to: string; title: string; sub: string; overdue?: boolean; action: string }

/** 지금 봐야 할 일만 모은다. 같은 실행의 중단, 실패, 막힘은 대개 한 원인이라 한 줄로 묶는다. */
function attention(d: HomeData) {
  const requests: Row[] = d.inbox.map((x) => ({
    key: inboxKey(x), title: inboxTitle(x), action: x.type !== 'proposal' && x.is_demo ? '프로젝트' : '요청 검토', sub: x.project_title,
    to: x.type !== 'proposal' && x.is_demo ? to(x.type === 'change' ? { project_id: x.project_id, run_id: x.run_id } : x) : `/inbox?open=${inboxKey(x)}`,
  }))
  const runs = new Map<number, { project_id: number; title: string; tab: string; notes: string[] }>()
  const add = (x: { run_id: number; project_id: number; project_title: string }, tab: string, note: string) => {
    const r = runs.get(x.run_id) ?? { project_id: x.project_id, title: x.project_title, tab, notes: [] }
    r.notes.push(note)
    runs.set(x.run_id, r)
  }
  d.failures.forEach((f) => add(f, 'tests', `검증 실패: ${f.title}`))
  d.blocked.forEach((t) => add(t, 'plan', `막힘: ${t.title}${t.blocked_reason ? ' — ' + t.blocked_reason : ''}`))
  d.nights.filter(broke).forEach((n) => add(n, 'develop', `밤 작업 ${AGENT_RESULT[n.result]}`))
  const rows: Row[] = []
  runs.forEach((r, id) => rows.push({ key: `r-${id}`, title: r.title, action: r.tab === 'tests' ? '테스트' : r.tab === 'plan' ? '계획' : '개발', sub: r.notes.join(', '), to: to({ project_id: r.project_id, run_id: id }, r.tab) }))
  const today = ymd()
  const tasks = d.tasks.map((t) => {
    const overdue = t.due_date! < today
    return { key: `t-${t.id}`, title: t.title, action: '계획', overdue, sub: `${t.project_title} · ${overdue ? `기한 지남 ${day(t.due_date!)}` : '오늘까지'}`, to: to(t, 'plan') }
  })
  return { tasks, requests, problems: rows }
}
const broke = (n: Night) => ['interrupted', 'failed', 'blocked', 'limit'].includes(n.result)
const SHOWN = 3

function WorkGroup({ title, icon: Icon, rows, empty }: { title: string; icon: LucideIcon; rows: Row[]; empty: string }) {
  const [all, setAll] = useState(false)
  return (
    <section>
      <h3><Icon size={17} aria-hidden="true" />{title} <span>{rows.length}</span></h3>
      {rows.length ? <div className="list">{rows.slice(0, all ? undefined : SHOWN).map((r) => (
        <Link key={r.key} to={r.to}>
          <span className="grow"><b>{r.title}</b><small className={r.overdue ? 'overdue' : undefined}>{r.sub}</small></span>
          <span className="work-action">{r.action}<ArrowRight size={15} aria-hidden="true" /></span>
        </Link>))}</div> : <small>{empty}</small>}
      {rows.length > SHOWN && <button type="button" className="link" aria-expanded={all} onClick={() => setAll(!all)}>
        {title} {all ? '접기' : `${rows.length}건 모두 보기`}
      </button>}
    </section>
  )
}

function Attention({ data }: { data: HomeData }) {
  const { tasks, requests, problems } = attention(data)
  const count = tasks.length + requests.length + problems.length
  return (
    <Panel className="c12" title={count ? `확인할 일 ${count}` : '확인할 일'}>
      {count ? <div className="home-work">
        <WorkGroup title="오늘 할 일" icon={CalendarCheck} rows={tasks} empty="오늘까지 마칠 일이 없습니다." />
        <WorkGroup title="받은 요청" icon={Inbox} rows={requests} empty="대기 중인 요청이 없습니다." />
        <WorkGroup title="막힌 일과 실패" icon={AlertTriangle} rows={problems} empty="막힘이나 실패가 없습니다." />
      </div> : <Empty>지금 확인할 일이 없습니다.</Empty>}
    </Panel>
  )
}

function Body({ d, show, period }: { d: HomeData; show: string; period: string }) {
  const v = d.virtual
  const target = useSession().settings.monthly_target_krw
  const stopped = d.nights.filter(broke).length
  const chart = (
    <Panel title={`${period} 작업 시간`}>
      {d.days.some((x) => x.direct || x.agent) ? <HoursChart rows={d.days.map((x) => ({ label: String(Number(x.date.slice(8))), title: day(x.date), direct: x.direct, agent: x.agent }))} />
        : <Empty action={<StartTimer />}>이 기간에 기록한 시간이 없습니다.</Empty>}
    </Panel>
  )
  const projects = (
    <Panel className="c12 home-projects" title="진행 중인 프로젝트" aside={<Link className="link" to={`/projects?show=${show}`}>전체 보기 <ArrowRight size={14} aria-hidden="true" /></Link>}>
      {d.projects.length ? <table className="cards"><thead><tr><th>프로젝트</th><th>상태</th><th className="n">직접 시간</th><th className="n">통과한 검증</th><th className="n">마감</th></tr></thead><tbody>
        {d.projects.map((p) => (
          <tr key={p.id}><td><Link to={to(p)}>{p.project_title}</Link><br /><small>{p.label}</small></td>
            <td className="wide"><div className="row"><StatusChip status={p.status} paused={p.paused} /><Risk items={p.risks} /></div></td>
            <td className="n" data-l="직접 시간">{hrs(p.direct_hours)}{p.target_hours && <small> / 목표 {hrs(p.target_hours)}</small>}</td>
            <td className="n" data-l="통과한 검증">{p.checks_total ? <Link className="check-link" to={to(p, 'tests')} aria-label={`${p.project_title} ${p.label} 테스트 · ${p.checks_passed} / ${p.checks_total} 통과`}>{p.checks_passed} / {p.checks_total}</Link> : <span className="mute">항목 없음</span>}</td>
            <td className="n" data-l="마감">{p.due_at ? day(p.due_at) : <span className="mute">없음</span>}</td></tr>
        ))}</tbody></table> : <Empty action={<Link className="btn primary" to="/projects/new">새 프로젝트</Link>}>진행 중인 프로젝트가 없습니다.</Empty>}
    </Panel>
  )
  return (
    <div className="dashboard">
      <StatusNotice />
      {d.unlinked.map((e) => <div key={e.key} className="notice"><span>ThinkLayer의 <b>{e.name}</b> 실행을 모으고 있습니다. 프로젝트를 연결하면 그 화면에서 볼 수 있습니다.</span>
        <FormButton className="btn small" label="연결" title={`${e.name} 실행 연결`} fields={() => [{ name: 'id', label: 'Studio 프로젝트', type: 'select', full: true, options: [['', `새 프로젝트 '${e.name}' 만들기`], ...new Map(d.projects.filter((p) => p.kind === 'internal').map((p) => [String(p.project_id), p.project_title]))] }]}
          onSubmit={async (v) => { const id = v.id ?? (await send<{ project_id: number }>('POST', '/projects', { title: e.name })).project_id; await send('PATCH', `/projects/${id}`, { engine_key: e.key }) }} /></div>)}
      <div className="cols2"><Attention data={d} />{projects}</div>
      <section className="panel stats" aria-label="요약">
        <div><h2>직접 작업</h2><strong>{hrs(d.direct_hours)}</strong><Spark values={d.days.map((x) => x.direct)} color="var(--direct)" />
          {d.available_set ? <><Bar value={d.direct_hours} max={d.available_hours} label={`지금까지 가용 ${hrs(d.available_hours)} 중 ${hrs(d.direct_hours)}`} /><small>지금까지 가용 {hrs(d.available_hours)}</small></> : <Link to="/calendar">가용시간 등록</Link>}</div>
        <div><h2>에이전트 실행</h2><strong>{hrs(d.agent_hours)}</strong><Spark values={d.days.map((x) => x.agent)} color="var(--agent)" /><small>{d.nights.length ? `지난밤 ${d.nights.length}건${stopped ? `, 그중 ${stopped}건 확인 필요` : ', 중단 없음'}` : '동시에 돌면 각각 더함, 대기 제외'}</small></div>
        <div><h2>절감 시간</h2><strong className={d.saved_hours == null ? 'none' : ''}>{d.saved_hours == null ? '비교 대기' : signedHrs(d.saved_hours).replace('+', '')}</strong>
          <small>{d.saved_hours == null ? '검수를 통과한 같은 과제의 비교 기준이 필요함' : `비교 기준보다 줄어든 직접시간, ${d.saved_count}건`}</small></div>
        <div><h2><Link to="/costs">비용</Link></h2><strong className={d.cost_count ? '' : 'none'}>{d.cost_count ? won(d.cost_actual + d.cost_estimate) : '기록 없음'}</strong>
          {d.cost_count > 0 && <Spark values={d.days.map((x) => x.cost)} color="#929ba8" />}
          {d.cost_count > 0 && <small>실제 {won(d.cost_actual)}, 추정 {won(d.cost_estimate)}{d.cost_unknown > 0 && `, 금액 미확인 ${d.cost_unknown}건 제외`}</small>}
          {d.budget_krw != null && <><Bar value={d.month_cost} max={d.budget_krw} tone={d.month_cost > d.budget_krw ? 'over' : ''} label={`월 예산 ${won(d.budget_krw)} 중 ${won(d.month_cost)}`} />
            <small>이번 달 {won(d.month_cost)} / 예산 {won(d.budget_krw)}{d.month_cost > d.budget_krw && `, ${won(d.month_cost - d.budget_krw)} 초과`}</small></>}</div>
        {!v && <div><h2>월 매출 목표</h2><strong className={target == null ? 'none' : ''}>{target == null ? '입력 전' : won(target)}</strong>
          {target == null ? <Link to="/settings">목표 입력</Link> : <small>실제 입금은 외주 플랫폼에서 확인</small>}</div>}
        {v && <div><h2>{v.month.slice(5).replace(/^0/, '')}월 가상 인수액</h2><strong>{won(v.amount_krw)}</strong>
          {v.target_krw != null && <><Bar value={v.amount_krw} max={v.target_krw} label={`목표 ${won(v.target_krw)} 중 ${won(v.amount_krw)}`} /><small>목표 {won(v.target_krw)}</small></>}<small>실제 매출이 아님, {v.count}건</small></div>}
      </section>
      {chart}
    </div>
  )
}

export const RateFacts = ({ v }: { v: Virtual }) => (v.target_krw == null
  ? <Empty action={<Link className="btn" to="/settings">목표 입력</Link>}>월 목표액을 입력하면 필요한 시간당 단가를 계산합니다.</Empty>
  : <dl className="kv"><dt>목표까지</dt><dd>{won(Math.max(0, v.target_krw - v.amount_krw))}</dd><dt>남은 가용시간</dt><dd>{hrs(v.hours_left)}</dd>
    <dt>지금 필요한 단가</dt><dd>{v.rate_needed == null ? '가용시간 없음' : `${won(v.rate_needed)}/시간`}</dd><dt>월초 기준 단가</dt><dd>{v.rate_at_start == null ? '가용시간 없음' : `${won(v.rate_at_start)}/시간`}</dd>
    <dt>이번 달 실제 효율</dt><dd>{v.effective_hourly == null ? '미산정' : `${won(v.effective_hourly)}/시간`}<small> 수주하지 못한 시간과 공통 운영 포함</small></dd></dl>)
