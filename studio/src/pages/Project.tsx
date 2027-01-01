import { AlertTriangle, Lock } from 'lucide-react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'
import { refresh, send, useApi } from '../api'
import { CLOSED, day, dayTime, activity, ENV, FLOW, hrs, STATUS, won } from '../format'
import { RunningTimer, StartTimer, useSession } from '../shell'
import type { Detail, Status } from '../types'
import { Act, Chip, Empty, FormButton, Loaded, Panel, Risk, StatusChip } from '../ui'
import Drafts from './Drafts'
import ProjectActions from './ProjectActions'
import { ScreensTab } from './Screens'
import ProjectReport from './ProjectReport'
import { BuildTab, ChatTab, DecisionsTab, DeliveryTab, PlanTab, ProfitTab, RequirementsTab, RetroTab, TestsTab } from './tabs'

const TABS: [string, string][] = [['overview', '개요'], ['project', 'Project MCP'], ['drafts', '외주 초안'], ['requirements', '요구사항'], ['chat', '대화'], ['plan', '계획'], ['develop', '개발'], ['screens', '화면'], ['decisions', '결정'], ['tests', '테스트'], ['delivery', '납품'], ['profit', '수익성'], ['retro', '회고']]
const GO: Partial<Record<Status, string>> = { proposal: '제안 단계로', agreed: '요구사항과 금액 합의', develop: '개발 시작', verify: '검수로 보내기', done: '완료', deliver: '납품', retro: '회고로' }

export default function Project() {
  const { id } = useParams()
  const [q] = useSearchParams()
  const state = useApi<Detail>(`/projects/${id}${q.get('run') ? `?run=${q.get('run')}` : ''}`)
  return <Loaded state={state}>{(d) => <View key={d.run.id} d={d} tab={q.get('tab') ?? 'overview'} />}</Loaded>
}

function View({ d, tab }: { d: Detail; tab: string }) {
  const go = useNavigate()
  const { timer } = useSession()
  const { run } = d
  const canDraft = run.kind === 'internal' && !run.is_demo
  const tabs = TABS.filter(([k]) => !['drafts', 'project'].includes(k) || canDraft).filter(([k]) => (k !== 'chat' || d.messages.length > 0 || run.kind !== 'internal' || !d.readonly)).map(([k, n]) => [k, k === 'profit' && run.kind === 'internal' ? '시간과 비용' : n] as const)
  const href = (t: string) => `/projects/${run.project_id}?run=${run.id}&tab=${t}`
  const base = `/runs/${run.id}`
  const View = { project: canDraft ? ProjectReport : undefined, drafts: canDraft ? Drafts : undefined, requirements: RequirementsTab, chat: ChatTab, plan: PlanTab, develop: BuildTab, screens: ScreensTab, decisions: DecisionsTab, tests: TestsTab, delivery: DeliveryTab, profit: ProfitTab, retro: RetroTab }[tab]
  const forward = d.next.filter((s) => !['stopped', 'lost'].includes(s) && !(s === 'develop' && ['verify', 'deliver'].includes(run.status)))
  const back = d.next.includes('develop') && ['verify', 'deliver'].includes(run.status)
  const hold = (kind: string, on: boolean) => send('POST', `${base}/hold`, { kind, on })
  return (
    <>
      <div className="runhead">
        <div className="head"><h1>{run.project_title}</h1><StatusChip status={run.status} paused={run.paused} /><Risk items={d.metrics.risks} />{run.kind === 'simulation' && <Chip tone="info">모의 외주{run.blind === 'practice' ? ' 연습용' : run.blind === 'unblinded' ? ' 비블라인드' : ''}</Chip>}
          {timer?.run_id === run.id ? <RunningTimer timer={timer} /> : !timer && !d.readonly && <StartTimer runId={run.id} />}
          {!run.is_demo && <ProjectActions id={run.project_id} title={run.project_title} goal={run.goal} gone={() => { go('/projects', { replace: true }); setTimeout(refresh) }} />}</div>
        <div className="meta"><span>{run.scenario_key ? <>가상 <b>{run.virtual_day}일차</b>{run.due_vday != null && ` / 납기 ${run.due_vday}일차`}</> : <>마감 <b>{run.due_at ? day(run.due_at) : '없음'}</b></>}</span>
          <span>직접 <b>{hrs(d.metrics.direct_hours)}</b>{run.target_hours && ` / 목표 ${hrs(run.target_hours)}`}{run.cap_hours && `, 상한 ${hrs(run.cap_hours)}`}</span>
          <span>검증 <b>{d.metrics.checks_passed} / {d.metrics.checks_total}</b></span>{run.kind !== 'internal' && <span>계약 <b>{won(run.contract_krw)}</b></span>}
          {d.runs.length > 1 ? <label className="row">실행 <select className="w" value={run.id} onChange={(e) => go(`/projects/${run.project_id}?run=${e.target.value}&tab=${tab}`)}>{d.runs.map((r) => <option key={r.id} value={r.id}>{r.label} · {STATUS[r.status]}</option>)}</select></label> : <span>{run.label}, {ENV[run.env]}</span>}</div>
        <nav className="tabs" aria-label="프로젝트 화면">{tabs.map(([k, n]) => <Link key={k} to={href(k)} aria-current={k === tab ? 'page' : undefined}>{n}</Link>)}</nav>
        <label className="tabsel"><select aria-label="프로젝트 화면" value={tab} onChange={(e) => go(href(e.target.value))}>{tabs.map(([k, n]) => <option key={k} value={k}>{n}</option>)}</select></label>
      </div>
      {d.readonly && <div className="notice"><Lock size={18} /><span>{d.readonly} 내용은 볼 수 있습니다.</span>{run.paused && !run.is_demo && <Act className="btn small" done="재개했습니다." run={() => hold('paused', false)}>재개</Act>}</div>}
      {View ? <View d={d} /> : tab === 'overview' ? (
        <>
          <Panel>
            <ol className="flow" aria-label="진행 단계">{FLOW[run.kind].map((s) => { const at = FLOW[run.kind].indexOf(run.status); const i = FLOW[run.kind].indexOf(s); return <li key={s} className={i < at ? 'past' : i === at ? 'now' : ''} aria-current={i === at ? 'step' : undefined}>{STATUS[s]}</li> })}</ol>
            {['stopped', 'lost'].includes(run.status) && <p>{STATUS[run.status]}: {run.close_reason}</p>}
            {d.gates.length > 0 && !d.readonly && <div className="notice warn"><AlertTriangle size={18} /><span>{run.status === 'deliver' ? '인수' : '다음 단계'} 전에 채울 것: {d.gates.join(', ')}</span></div>}
            {(!d.readonly || run.status === 'accepted') && <div className="row">
              {forward.map((s) => <Act key={s} className="btn primary" disabled={s === 'done' && d.gates.length > 0} done={`${STATUS[s]} 단계로 바꿨습니다.`} run={() => send('POST', `${base}/status`, { to: s })}>{GO[s]}</Act>)}
              {run.status === 'deliver' && <Link className="btn primary" to={href('delivery')}>인수 확인하기</Link>}
              {back && <FormButton label={run.status === 'deliver' ? '납품 반려' : '개발로 되돌리기'} title="개발로 되돌리기" submit="되돌리기" fields={[{ name: 'reason', label: '이유', type: 'textarea', required: true }]} onSubmit={(v) => send('POST', `${base}/status`, { to: 'develop', ...v })} />}
              {!d.readonly && <><Act className="btn" run={() => hold('customer_wait', !d.holds.includes('customer_wait'))}>{d.holds.includes('customer_wait') ? '고객 대기 끝' : '고객 대기 시작'}</Act>
                <Act className="btn" run={() => hold('paused', true)}>일시정지</Act>
                {(d.next.includes('lost') || d.next.includes('stopped')) && <FormButton className="btn danger" label="그만두기" title="실행 그만두기" submit="그만두기" done="이유와 함께 남겼습니다." fields={[
                  { name: 'to', label: '구분', type: 'select', options: { ...(d.next.includes('lost') ? { lost: '수주하지 못함' } : {}), stopped: '중단' } }, { name: 'reason', label: '이유', type: 'textarea', required: true, hint: '기록은 지우지 않고 분석에 남깁니다.' }]}
                  onSubmit={(v) => send('POST', `${base}/status`, v)} />}</>}
            </div>}
          </Panel>
          <div className="cols2">
            <div className="stack c8">
              {run.goal && <Panel title="목표"><p className="pre">{run.goal}</p></Panel>}
              {d.scenario && <Panel title="의뢰 내용"><p>{d.scenario.summary}</p><p className="sub">{d.scenario.source_note} <a href={d.scenario.source} target="_blank" rel="noreferrer">공고 주소</a></p></Panel>}
              {d.metrics.blocked.length > 0 && <Panel title="막힌 작업"><ul className="tight">{d.metrics.blocked.map((b, i) => <li key={i}>{b}</li>)}</ul></Panel>}
              <Panel title="활동">{d.activity.length ? <div className="list">{d.activity.slice(0, 12).map((a) => <div key={a.id}><span className="grow"><b>{a.title || activity(a)}</b><small>{activity(a)}{a.reason && `: ${a.reason}`}</small></span><small>{dayTime(a.created_at)}</small></div>)}</div> : <Empty>활동이 없습니다.</Empty>}</Panel>
            </div>
            <div className="stack c4">
              <Panel title="실행 조건"><dl className="kv"><dt>환경</dt><dd>{ENV[run.env]}</dd>{run.persona && <><dt>고객 유형</dt><dd>{d.scenario?.personas.find((p) => p.key === run.persona)?.name}</dd></>}{run.seed != null && run.scenario_key && <><dt>데이터 번호</dt><dd>{run.seed}</dd></>}
                {Object.entries(run.conditions).map(([k, v]) => <div key={k} style={{ display: 'contents' }}><dt>{k}</dt><dd>{v}</dd></div>)}{run.prior_exposure && <><dt>주의</dt><dd>앞선 풀이를 본 상태</dd></>}</dl>
                {!d.readonly && <FormButton className="btn" label="조건 고치기" title="실행 조건" fields={[{ name: 'label', label: '실행 이름', value: run.label, required: true }, { name: 'target_hours', label: '목표 직접시간', type: 'number', value: run.target_hours }, { name: 'budget_krw', label: '비용 예산(원)', type: 'number', step: '1', value: run.budget_krw },
                  { name: 'model', label: '모델', value: run.conditions['모델'], hint: '비교할 때 차이로 표시합니다.' }, { name: 'effort', label: '작업 강도', value: run.conditions['작업 강도'] }]}
                  onSubmit={({ model, effort, ...v }) => send('PATCH', base, { ...v, conditions: { ...run.conditions, ...(model ? { 모델: model } : {}), ...(effort ? { '작업 강도': effort } : {}) } })} />}</Panel>
              <Panel title="기다린 시간"><dl className="kv"><dt>고객 대기</dt><dd>{hrs(d.metrics.wait_hours)}</dd><dt>일시정지</dt><dd>{hrs(d.metrics.paused_hours)}</dd><dt>착수 후 경과</dt><dd>{d.metrics.elapsed_hours == null ? '착수 전' : hrs(d.metrics.elapsed_hours)}</dd></dl></Panel>
              {CLOSED.includes(run.status) && !run.is_demo && <Panel title="다시 해보기"><p className="sub">같은 과제를 다른 환경에서 진행해 직접시간을 비교합니다.</p><ReplicateButton d={d} /></Panel>}
            </div>
          </div>
        </>
      ) : <Empty action={<Link className="btn" to={href('overview')}>개요로</Link>}>없는 화면입니다.</Empty>}
    </>
  )
}

export function ReplicateButton({ d }: { d: Detail }) {
  const go = useNavigate()
  return <FormButton label="재실험 만들기" title="재실험 만들기" submit="만들기" fields={[{ name: 'label', label: '실행 이름', required: true, value: `실행 ${d.runs.length + 1}` }, { name: 'env', label: '환경', type: 'select', options: ENV, value: 'C' }, { name: 'model', label: '모델' }]}
    onSubmit={async ({ model, ...v }) => { const r = await send<{ project_id: number; run_id: number }>('POST', `/runs/${d.run.id}/replicate`, { ...v, conditions: model ? { 모델: model } : {} }); go(`/projects/${r.project_id}?run=${r.run_id}`) }} />
}
