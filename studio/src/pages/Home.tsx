import { ArrowRight, Bot, CircleAlert } from 'lucide-react'
import { Link, useSearchParams } from 'react-router'
import { send, useApi } from '../api'
import { HoursChart, Spark } from '../charts'
import { activity, BLOCK, clock, day, dayTime, hrs, minutes, RESULT, signedHrs, won, ymd } from '../format'
import { StartTimer, useSession } from '../shell'
import type { AgentSession, Audit, Day, InboxItem, Point, ProjectRow, Task, Virtual } from '../types'
import { Act, Bar, Empty, Loaded, Panel, Risk, Segmented, StatusChip, useNarrow } from '../ui'

interface HomeData {
  days: Point[]; direct_hours: number; agent_hours: number; saved_hours: number | null; saved_count: number; available_hours: number; available_set: boolean; available_left: number
  cost_actual: number; cost_estimate: number; cost_unknown: number; cost_count: number; budget_krw: number | null; virtual: Virtual | null; projects: ProjectRow[]; inbox: InboxItem[]
  today: Day; tasks: (Task & { project_title: string; project_id: number })[]; blocked: (Task & { project_title: string; project_id: number })[]
  failures: { id: number; title: string; actual: string; created_at: string; run_id: number; project_id: number; project_title: string }[]; recent: Audit[]; nights: AgentSession[]
}
const PERIOD: [string, string][] = [['week', '이번 주'], ['month', '이번 달'], ['30d', '최근 30일']]
const to = (x: { project_id: number; run_id?: number; id?: number }, tab?: string) => `/projects/${x.project_id}?run=${x.run_id ?? x.id}${tab ? `&tab=${tab}` : ''}`
export const inboxTitle = (x: InboxItem) => (x.type === 'change' ? `변경 요청: ${x.title}` : x.type === 'acceptance' ? '납품 인수 확인' : `ThinkLayer 제안: ${x.title}`)
export const inboxKey = (x: InboxItem) => (x.type === 'proposal' ? `p-${x.workspace}-${x.project}-${x.key}` : `${x.type}-${x.id}`)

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
      <div className="head"><h1>{new Intl.DateTimeFormat('ko-KR', { timeZone: 'Asia/Seoul', month: 'long', day: 'numeric', weekday: 'long' }).format(new Date())}</h1>
        {filters.length > 1 && <Segmented label="보여줄 기록" value={show} options={filters} onChange={(v) => set('show', v)} />}
        <Segmented label="기간" value={period} options={PERIOD} onChange={(v) => set('period', v)} /></div>
      {show === 'demo' && <p className="notice sim"><CircleAlert size={18} /><span>화면을 둘러보기 위한 예시입니다. 실제 통계에 더하지 않습니다.</span></p>}
      {!settings.simulation_enabled && !settings.hint_dismissed && (
        <div className="notice"><span>가상 고객과 외주 전 과정을 연습하려면 설정에서 모의 외주 실험을 켤 수 있습니다.</span>
          <Link className="btn small" to="/settings">설정 열기</Link><Act className="btn small" run={() => send('PATCH', '/settings', { hint_dismissed: true })}>닫기</Act></div>
      )}
      <Loaded state={state}>{(d) => <Body d={d} show={show} period={PERIOD.find((p) => p[0] === period)![1]} />}</Loaded>
    </>
  )
}

function Body({ d, show, period }: { d: HomeData; show: string; period: string }) {
  const v = d.virtual
  const narrow = useNarrow()
  const failedNight = d.nights.filter((n) => n.result === 'interrupted' || n.result === 'failed')
  const urgent = (
    <>
          <Panel title={`결정할 일${d.inbox.length ? ` ${d.inbox.length}` : ''}`} aside={show !== 'demo' && <Link className="link" to="/inbox">모두 보기</Link>}>
            {d.inbox.length ? <div className="list">{d.inbox.slice(0, 4).map((x) => (
              <Link key={inboxKey(x)} to={x.type !== 'proposal' && x.is_demo ? to(x.type === 'change' ? { project_id: x.project_id, run_id: x.run_id } : x) : `/inbox?open=${inboxKey(x)}`}>
                <span className="grow"><b>{inboxTitle(x)}</b><small>{x.project_title}</small></span><ArrowRight size={18} aria-hidden="true" /></Link>))}</div> : <Empty>지금 결정할 일이 없습니다.</Empty>}
          </Panel>
          {d.nights.length > 0 && <Panel title="지난밤 에이전트 작업"><div className="list">{d.nights.map((n) => (
            <Link key={n.id} to={to(n, 'develop')}><Bot size={20} aria-hidden="true" /><span className="grow"><b>{n.project_title}</b><small>{n.agent}, {clock(n.started_at)}~{clock(n.ended_at)}, {RESULT[n.result]}</small>
              {n.note && <small className="sub">{n.note}</small>}{failedNight.includes(n) && n.checkpoint && <small className="sub">남은 지점: {n.checkpoint}</small>}</span>{failedNight.includes(n) && <Risk items={['확인 필요']} />}</Link>))}</div></Panel>}
    </>
  )
  const main = (
    <>
          <Panel title="진행 중인 프로젝트" aside={<Link className="link" to={`/projects?show=${show}`}>전체 보기</Link>}>
            {d.projects.length ? <table className="cards"><thead><tr><th>프로젝트</th><th>상태</th><th className="n">직접 시간</th><th className="n">통과한 검증</th></tr></thead><tbody>
              {d.projects.map((p) => (
                <tr key={p.id}><td><Link to={to(p)}>{p.project_title}</Link><br /><small>{p.label}{p.due_at && `, 마감 ${day(p.due_at)}`}</small></td>
                  <td className="wide"><div className="row"><StatusChip status={p.status} paused={p.paused} /><Risk items={p.risks} />{p.blocked.length > 0 && <Risk items={[`막힘 ${p.blocked.length}`]} />}</div></td>
                  <td className="n" data-l="직접 시간">{hrs(p.direct_hours)}{p.target_hours && <><br /><small>목표 {hrs(p.target_hours)}</small></>}</td>
                  <td className="n" data-l="통과한 검증">{p.checks_total ? `${p.checks_passed} / ${p.checks_total}` : <span className="mute">항목 없음</span>}</td></tr>
              ))}</tbody></table> : <Empty action={<Link className="btn primary" to="/projects/new">새 프로젝트</Link>}>진행 중인 프로젝트가 없습니다.</Empty>}
          </Panel>
          <Panel title={`${period} 작업 시간`}>
            {d.days.some((x) => x.direct || x.agent) ? <HoursChart rows={d.days.map((x) => ({ label: String(Number(x.date.slice(8))), title: day(x.date), direct: x.direct, agent: x.agent }))} />
              : <Empty action={<StartTimer />}>이 기간에 기록한 시간이 없습니다.</Empty>}
          </Panel>
          <div className="cols2">
            <Panel className="c6" title="할 일">{d.tasks.length ? <div className="list">{d.tasks.map((t) => (
              <Link key={t.id} to={to(t, 'plan')}><span className="grow"><b>{t.title}</b><small>{t.project_title}{t.blocked_reason && `: ${t.blocked_reason}`}</small></span>
                {t.status === 'blocked' ? <Risk items={['막힘']} /> : t.due_date && <small className={t.due_date < ymd() ? 'late' : ''}>{t.due_date < ymd() ? `기한 지남 ${day(t.due_date)}` : day(t.due_date)}</small>}</Link>))}</div> : <Empty>남은 작업이 없습니다.</Empty>}</Panel>
            <Panel className="c6" title="최근 활동">{d.recent.length ? <div className="list">{d.recent.slice(0, 6).map((a) => (
              <Link key={a.id} to={to(a)}><span className="grow"><b>{a.title || activity(a)}</b><small>{activity(a)}, {a.project_title}</small></span><small>{dayTime(a.created_at)}</small></Link>))}</div> : <Empty>활동이 없습니다.</Empty>}</Panel>
          </div>
    </>
  )
  const side = (
    <>
          {d.failures.length > 0 && <Panel title="검증 실패"><div className="list">{d.failures.map((f) => <Link key={f.id} to={to({ project_id: f.project_id, run_id: f.run_id }, 'tests')}><span className="grow"><b>{f.title}</b><small>{f.actual || '실제 결과 기록 없음'}</small></span><small>{dayTime(f.created_at)}</small></Link>)}</div></Panel>}
          <Panel title="오늘 일정" aside={<Link className="link" to="/calendar">일정 보기</Link>}>
            {d.today.blocks.length ? <><p>오늘 가용 <b>{hrs(d.today.hours)}</b>{d.available_set && <span className="mute">, 이번 주 남은 가용 {hrs(d.available_left)}</span>}</p>
              <div className="day">{d.today.blocks.map((b, i) => <div key={i} className={b.kind}><span className="num">{minutes(b.start_min)}~{minutes(b.end_min)}</span><span>{BLOCK[b.kind]}</span></div>)}</div></> : <Empty action={<Link className="btn" to="/calendar">시간표 만들기</Link>}>등록한 일정이 없습니다.</Empty>}
          </Panel>
          {v && <Panel title="목표까지"><RateFacts v={v} /></Panel>}
    </>
  )
  return (
    <>
      <section className="panel stats" aria-label="요약">
        <div><h2>직접 작업</h2><strong>{hrs(d.direct_hours)}</strong><Spark values={d.days.map((x) => x.direct)} color="var(--direct)" />
          {d.available_set ? <><Bar value={d.direct_hours} max={d.available_hours} label={`지금까지 가용 ${hrs(d.available_hours)} 중 ${hrs(d.direct_hours)}`} /><small>지금까지 가용 {hrs(d.available_hours)}</small></> : <Link to="/calendar">가용시간 등록</Link>}</div>
        <div><h2>에이전트 실행</h2><strong>{hrs(d.agent_hours)}</strong><Spark values={d.days.map((x) => x.agent)} color="var(--agent)" /><small>동시에 돌면 각각 더함, 대기 제외</small></div>
        <div><h2>절감 시간</h2><strong className={d.saved_hours == null ? 'none' : ''}>{d.saved_hours == null ? '비교 대기' : signedHrs(d.saved_hours).replace('+', '')}</strong>
          <small>{d.saved_hours == null ? '검수를 통과한 같은 과제의 비교 기준이 필요함' : `비교 기준보다 줄어든 직접시간, ${d.saved_count}건`}</small></div>
        <div><h2>비용</h2><strong className={d.cost_count ? '' : 'none'}>{d.cost_count ? won(d.cost_actual + d.cost_estimate) : '기록 없음'}</strong>
          {d.cost_count > 0 && <Spark values={d.days.map((x) => x.cost)} color="#929ba8" />}
          {d.cost_count > 0 && <small>실제 {won(d.cost_actual)}, 추정 {won(d.cost_estimate)}{d.cost_unknown > 0 && `, 금액 미확인 ${d.cost_unknown}건 제외`}</small>}
          {d.budget_krw != null && d.cost_count > 0 && period === '이번 달' && <Bar value={d.cost_actual + d.cost_estimate} max={d.budget_krw} tone={d.cost_actual + d.cost_estimate > d.budget_krw ? 'over' : ''} label={`월 예산 ${won(d.budget_krw)}`} />}</div>
        {v && <div><h2>{v.month.slice(5).replace(/^0/, '')}월 가상 인수액</h2><strong>{won(v.amount_krw)}</strong>
          {v.target_krw != null && <><Bar value={v.amount_krw} max={v.target_krw} label={`목표 ${won(v.target_krw)} 중 ${won(v.amount_krw)}`} /><small>목표 {won(v.target_krw)}</small></>}<small>실제 매출이 아님, {v.count}건</small></div>}
      </section>

      {/* 좁은 화면에서는 CSS로 순서만 바꾸지 않고 문서 순서를 바꿔, 보이는 순서와 키보드·낭독 순서를 맞춘다 */}
      {narrow ? <div className="stack">{urgent}{main}{side}</div> : <div className="cols2"><div className="stack c8">{main}</div><div className="stack c4">{urgent}{side}</div></div>}
    </>
  )
}

export const RateFacts = ({ v }: { v: Virtual }) => (v.target_krw == null
  ? <Empty action={<Link className="btn" to="/settings">목표 입력</Link>}>월 목표액을 입력하면 필요한 시간당 단가를 계산합니다.</Empty>
  : <dl className="kv"><dt>목표까지</dt><dd>{won(Math.max(0, v.target_krw - v.amount_krw))}</dd><dt>남은 가용시간</dt><dd>{hrs(v.hours_left)}</dd>
    <dt>지금 필요한 단가</dt><dd>{v.rate_needed == null ? '가용시간 없음' : `${won(v.rate_needed)}/시간`}</dd><dt>월초 기준 단가</dt><dd>{v.rate_at_start == null ? '가용시간 없음' : `${won(v.rate_at_start)}/시간`}</dd>
    <dt>이번 달 실제 효율</dt><dd>{v.effective_hourly == null ? '미산정' : `${won(v.effective_hourly)}/시간`}<small> 수주하지 못한 시간과 공통 운영 포함</small></dd></dl>)
