import { Trace } from './Trace'
import { PlanComparison } from './PlanComparison'
import { AlertTriangle, ArrowRight, Check, Download, X } from 'lucide-react'
import { useRef, useState } from 'react'
import { Link } from 'react-router'
import { type ApiError, send } from '../api'
import { CATEGORY, clock, CLOSED, COST, day, dayTime, fromLocal, hrs, RECEIPT, RESULT, signedHrs, TASK, toLocal, TOUCH, won, ymd } from '../format'
import type { Cost, Detail, Grade, Requirement, Task, TimeEntry } from '../types'
import { Act, Chip, Dialog, Empty, FormButton, Panel, patch, post, useToast, type FieldDef, type Values } from '../ui'
import { Activity, LinkEngine } from './Activity'
import { ChangeDecision } from './Decide'

type P = { d: Detail }
const reqOptions = (d: Detail): [string, string][] => [['', '연결하지 않음'], ...d.requirements.map((r) => [String(r.id), r.title] as [string, string])]
const link = (v: Values): Values => ({ ...v, requirement_id: v.requirement_id ? Number(v.requirement_id) : null })
const recentHour = () => toLocal(new Date(Date.now() - 3600_000).toISOString())

export function RequirementsTab({ d }: P) {
  const can = !d.readonly
  const agreed = d.baselines.length > 0
  const base = `/runs/${d.run.id}`
  const fields = (r?: Requirement): FieldDef[] => [
    { name: 'title', label: '요구사항', required: true, full: true, value: r?.title }, { name: 'body', label: '설명', type: 'textarea', value: r?.body },
    { name: 'acceptance', label: '인수 기준', type: 'textarea', value: r?.acceptance, hint: '무엇을 보면 끝났다고 할 수 있는지' }, { name: 'scope', label: '범위', type: 'select', options: { in: '이번에 포함', out: '이번에는 제외' }, value: r?.scope }, { name: 'required', label: '인수에 필수', type: 'check', value: r?.required ?? true },
  ]
  const list = (scope: string) => d.requirements.filter((r) => r.scope === scope)
  const table = (rows: Requirement[]) => (
    <div className="list">{rows.map((r) => { const t = d.tests.filter((x) => x.requirement_id === r.id); return (
      <div key={r.id}><span className="grow"><b>{r.title}</b>{r.body && <span className="sub pre">{r.body}</span>}<small>인수 기준: {r.acceptance || '아직 없음'}</small><small>{r.required ? '필수' : '선택'}, 검증 {t.length ? `${t.filter((x) => x.results[0]?.result === 'pass').length}/${t.length} 통과` : '없음'}{r.revision > 1 && `, ${r.revision}차 수정`}</small></span>
        {can && <FormButton className="btn small" label="수정" title="요구사항 수정" fields={() => fields(r)} onSubmit={patch(`/requirements/${r.id}`)} />}</div>) })}</div>)
  return (
    <div className="cols2">
      <div className="stack c8">
        <Panel title="이번에 할 것" aside={can && <FormButton className="btn small" label="요구사항 추가" title="요구사항 추가" fields={() => fields()} onSubmit={post(`${base}/requirements`)} />}>
          {agreed && can && <p className="sub">이미 합의한 범위입니다. 금액이나 기한이 달라지면 변경 요청으로 남기세요.</p>}
          {list('in').length ? table(list('in')) : <Empty>확인한 요구사항을 한 줄씩 적으세요. 합의하려면 하나 이상 필요합니다.</Empty>}</Panel>
        {list('out').length > 0 && <Panel title="하지 않기로 한 것">{table(list('out'))}</Panel>}
        {agreed && <Panel title="합의한 기준선"><div className="list">{d.baselines.map((b) => <div key={b.id}><details className="grow"><summary><b>v{b.version}</b> {b.reason}, {won(b.contract_krw)}, 마감 {day(b.due_at)}</summary><ul className="tight sub" style={{ paddingTop: 8 }}>{b.requirements.map((r) => <li key={r.id}>{r.title}</li>)}</ul></details><small>{dayTime(b.created_at)}</small></div>)}</div></Panel>}
      </div>
      <div className="stack c4"><Panel title="변경 요청" aside={can && ['develop', 'verify', 'deliver'].includes(d.run.status) && <FormButton className="btn small" label="추가" title="변경 요청 추가" fields={[
        { name: 'title', label: '무엇이 바뀌나', required: true, full: true }, { name: 'body', label: '설명', type: 'textarea' }, { name: 'delta_krw', label: '추가 금액(원)', type: 'number', value: 0, required: true, min: -1e12, step: '1' }, { name: 'delta_hours', label: '추가 시간', type: 'number', value: 0, required: true, min: -10000 }, { name: 'delta_days', label: '기한 연장(일)', type: 'number', value: 0, required: true, min: -3650, step: '1' }]} onSubmit={post(`${base}/changes`)} />}>
        {d.changes.length ? d.changes.map((c) => <div key={c.id} className="stack"><h3>{c.title}</h3><ChangeDecision c={c} disabled={!can} now={{ contract_krw: d.run.contract_krw, target_hours: d.run.target_hours, due_at: d.run.due_at, scenario: !!d.run.scenario_key, virtual_day: d.run.virtual_day }} /></div>) : <Empty>변경 요청이 없습니다.</Empty>}</Panel></div>
    </div>
  )
}

export function ChatTab({ d }: P) {
  const { run } = d
  const toast = useToast()
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  // 응답을 못 받아 다시 보내도 서버가 같은 메시지로 알아보도록 번호를 유지한다.
  const key = useRef(crypto.randomUUID())
  const sim = !!run.scenario_key
  const submit = async () => {
    if (!text.trim()) return
    setBusy(true)
    setError('')
    try {
      await send('POST', `/runs/${run.id}/messages`, { body: text, client_key: key.current })
      setText('')
      key.current = crypto.randomUUID()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <Panel title={sim ? '가상 고객과 대화' : '메모와 주고받은 내용'} aside={sim && !d.readonly && <Act className="btn small" run={async () => {
      const r = await send<{ virtual_day: number; moved: boolean }>('POST', `/runs/${run.id}/advance`, { from_day: run.virtual_day, from_event: d.event_no })
      toast(r.moved ? `가상 ${r.virtual_day}일차입니다.` : '더 진행할 일정이 없습니다.')
    }}>다음 사건으로 이동</Act>}>
      {sim && <p className="sub">한 번에 한 가지씩 물어보면 답합니다. 묻지 않은 조건은 알려주지 않습니다. 가상 날짜를 옮겨도 실제 작업시간은 늘지 않습니다.</p>}
      <div className="chat" tabIndex={0} role="log" aria-label="대화">{d.messages.map((m) => <div key={m.id} className={`msg ${m.author}`}><small>{m.author === 'me' ? '나' : m.author === 'customer' ? '가상 고객' : '알림'}, {m.virtual_day != null && sim ? `${m.virtual_day}일차` : dayTime(m.created_at)}</small><p>{m.body}</p></div>)}
        {!d.messages.length && <Empty>{sim ? '제작에 필요한 조건을 고객에게 물어보세요.' : '남긴 내용이 없습니다.'}</Empty>}{d.waiting_reply && <p className="mute">고객이 아직 답하지 않았습니다. 다음 사건으로 이동하면 답이 옵니다.</p>}</div>
      {!d.readonly && <form className="composer" onSubmit={(e) => { e.preventDefault(); void submit() }}><textarea aria-label="메시지" rows={2} value={text} maxLength={4000} placeholder={sim ? '예: 규격 상한과 같은 값은 어떻게 판정하나요?' : '기록할 내용'} onChange={(e) => setText(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) void submit() }} /><button className="btn primary" disabled={busy || !text.trim()}>{busy ? '보내는 중' : '보내기'}</button></form>}
      {error && <p className="notice bad" role="alert"><AlertTriangle size={18} />{error}</p>}
    </Panel>
  )
}

export function PlanTab({ d }: P) {
  const base = `/runs/${d.run.id}`
  const fields = (t?: Task): FieldDef[] => [
    { name: 'title', label: '작업', required: true, full: true, value: t?.title }, { name: 'est_hours', label: '예상 직접시간', type: 'number', value: t?.est_hours }, { name: 'due_date', label: '기한', type: 'date', value: t?.due_date },
    { name: 'priority', label: '우선순위', type: 'select', options: { high: '높음', normal: '보통', low: '낮음' }, value: t?.priority ?? 'normal' }, { name: 'assignee', label: '담당', value: t?.assignee ?? '나', required: true }, { name: 'status', label: '상태', type: 'select', options: TASK, value: t?.status ?? 'todo' }, { name: 'blocked_reason', label: '막힌 이유', value: t?.blocked_reason, full: true },
    { name: 'requirement_id', label: '요구사항', type: 'select', options: reqOptions(d), value: t?.requirement_id }, { name: 'depends_on', label: '먼저 끝나야 할 작업', type: 'select', options: [['', '없음'], ...d.tasks.filter((x) => x.id !== t?.id).map((x) => [String(x.id), x.title] as [string, string])], value: t?.depends_on },
  ]
  const fix = (v: Values) => ({ ...link(v), depends_on: v.depends_on ? Number(v.depends_on) : null })
  const left = d.tasks.filter((t) => t.status !== 'done')
  return (
    <div className="stack">
    <Panel title={`작업 ${d.metrics.tasks_done} / ${d.metrics.tasks_total}`} aside={!d.readonly && <FormButton className="btn small" label="작업 추가" title="작업 추가" fields={() => fields()} onSubmit={(v) => send('POST', `${base}/tasks`, fix(v))} />}>
      {left.length > 0 && <p className="sub">남은 예상 {hrs(left.reduce((a, t) => a + (t.est_hours ?? 0), 0))}{left.some((t) => t.est_hours == null) && `, 예상 시간 없는 작업 ${left.filter((t) => t.est_hours == null).length}개`}</p>}
      {d.tasks.length ? <div className="list">{d.tasks.map((t) => <div key={t.id}><span className="grow"><b>{t.title}</b><small>{t.assignee}{t.priority !== 'normal' && (t.priority === 'high' ? ' · 우선순위 높음' : ' · 우선순위 낮음')}{t.est_hours != null && `, 예상 ${hrs(t.est_hours)}`}{t.due_date && `, 기한 ${day(t.due_date)}`}{t.depends_on && `, 먼저: ${d.tasks.find((x) => x.id === t.depends_on)?.title}`}</small>{t.blocked_reason && <small className="sub">{t.blocked_reason}</small>}
        {d.run.kind === 'internal' && !d.run.is_demo && <Trace run={d.run.id} task={t.id} editable={!d.readonly && t.status !== 'done'} />}</span>
        <Chip tone={t.status === 'blocked' ? 'warn' : t.status === 'done' ? 'ok' : t.status === 'doing' ? 'info' : 'mute'} icon={t.status === 'blocked' ? <AlertTriangle size={13} /> : t.status === 'done' ? <Check size={13} /> : undefined}>{TASK[t.status]}</Chip>
        {!d.readonly && <FormButton className="btn small" label="수정" title="작업 수정" fields={() => fields(t)} onSubmit={(v) => send('PATCH', `/tasks/${t.id}`, fix(v))} />}</div>)}</div> : <Empty>할 일과 예상 시간을 적으면 일정에서 남은 가용시간과 비교합니다.</Empty>}
    </Panel>
    <PlanComparison d={d} />
    </div>
  )
}

export function BuildTab({ d }: P) {
  const base = `/runs/${d.run.id}`
  const m = d.metrics
  return (
    <div className="cols2">
      <div className="stack c8">{d.run.kind === 'internal' && !d.run.is_demo && <Panel title="자동으로 모은 실행" aside={<LinkEngine d={d} />}><Activity d={d} /></Panel>}<Panel title="직접 적은 실행" aside={!d.readonly && <FormButton className="btn small" label="실행 기록" title="에이전트 실행 기록" fields={() => [
        { name: 'agent', label: '에이전트', required: true, value: 'Claude Code' }, { name: 'result', label: '결과', type: 'select', options: RESULT }, { name: 'started_at', label: '시작', type: 'datetime-local', required: true, value: recentHour() }, { name: 'ended_at', label: '종료', type: 'datetime-local', required: true, value: toLocal(new Date().toISOString()) },
        { name: 'wait_minutes', label: '입력 대기(분)', type: 'number', value: 0, required: true, step: '1' }, { name: 'reference', label: '브랜치나 커밋' }, { name: 'note', label: '한 일', type: 'textarea' }, { name: 'checkpoint', label: '이어서 할 지점', type: 'textarea' }]}
        onSubmit={(v) => send('POST', `${base}/sessions`, { ...v, started_at: fromLocal(String(v.started_at)), ended_at: fromLocal(String(v.ended_at)) })} />}>
        <p className="sub">ThinkLayer에 기록하지 않는 도구로 한 일만 적습니다. 같은 일을 두 번 적으면 시간이 더해집니다.</p>
        {d.sessions.length ? <div className="list">{d.sessions.map((s) => <div key={s.id}><span className="grow"><b>{s.agent}</b><small>{dayTime(s.started_at)}~{clock(s.ended_at)}{s.wait_minutes > 0 && `, 대기 ${s.wait_minutes}분`}{s.reference && `, ${s.reference}`}</small>{s.note && <span className="sub">{s.note}</span>}{s.checkpoint && <small>이어서: {s.checkpoint}</small>}</span><Chip tone={s.result === 'done' ? 'ok' : s.result === 'handed_off' ? 'info' : 'warn'} icon={s.result === 'done' ? <Check size={13} /> : s.result === 'handed_off' ? <ArrowRight size={13} /> : <AlertTriangle size={13} />}>{RESULT[s.result]}</Chip></div>)}</div> : <Empty>기록한 실행이 없습니다.</Empty>}</Panel></div>
      <div className="stack c4"><Panel title="사람 개입" aside={!(d.readonly && !CLOSED.includes(d.run.status)) && !d.run.is_demo && <FormButton className="btn small" label="기록" title="사람 개입 기록" fields={() => [{ name: 'kind', label: '종류', type: 'select', options: TOUCH }, { name: 'happened_at', label: '시각', type: 'datetime-local', required: true, value: toLocal(new Date().toISOString()) }, { name: 'minutes', label: '걸린 시간(분)', type: 'number', required: true, value: 2, step: '1' }, { name: 'note', label: '내용', full: true }]}
        onSubmit={(v) => send('POST', `${base}/interventions`, { ...v, happened_at: fromLocal(String(v.happened_at)) })} />}>
        <dl className="kv">{Object.entries(TOUCH).map(([k, n]) => <div key={k} style={{ display: 'contents' }}><dt>{n}</dt><dd>{m.interventions[k]}회</dd></div>)}<dt>합계</dt><dd>{m.intervention_minutes}분</dd><dt>본업 시간 중</dt><dd>{m.work_touches}회, {m.work_minutes}분</dd></dl>
        {d.interventions.length > 0 && <div className="list">{d.interventions.map((i) => <div key={i.id}><span className="grow"><b>{TOUCH[i.kind]}</b><small>{dayTime(i.happened_at)}, {i.minutes}분{i.work && ', 본업 중'}</small>{i.note && <span className="sub">{i.note}</span>}</span></div>)}</div>}</Panel></div>
    </div>
  )
}

export function DecisionsTab({ d }: P) {
  return (
    <Panel title="결정" aside={!d.readonly && <FormButton className="btn small" label="결정 기록" title="결정 기록" fields={() => [{ name: 'title', label: '무엇을 정했나', required: true, full: true }, { name: 'choice', label: '선택', required: true, full: true }, { name: 'options', label: '검토한 다른 안', type: 'textarea' }, { name: 'reason', label: '이유', type: 'textarea', required: true }, { name: 'requirement_id', label: '요구사항', type: 'select', options: reqOptions(d) }]} onSubmit={(v) => send('POST', `/runs/${d.run.id}/decisions`, link(v))} />}>
      {d.decisions.length ? <div className="list">{d.decisions.map((x) => <div key={x.id}><span className="grow"><b>{x.title}: {x.choice}</b><span className="sub pre">{x.reason}</span>{x.options && <small>검토한 다른 안: {x.options}</small>}</span><small>{dayTime(x.created_at)}</small></div>)}</div> : <Empty>왜 그렇게 정했는지 남기면 회고와 인계에 씁니다. 결정은 고치지 않고 새로 추가합니다.</Empty>}
    </Panel>
  )
}

export function TestsTab({ d }: P) {
  const base = `/runs/${d.run.id}`
  return (
    <Panel title={`필수 검증 ${d.metrics.checks_passed} / ${d.metrics.checks_total} 통과`} aside={!d.readonly && <FormButton className="btn small" label="검증 항목 추가" title="검증 항목 추가" fields={() => [{ name: 'title', label: '확인할 것', required: true, full: true }, { name: 'requirement_id', label: '요구사항', type: 'select', options: reqOptions(d) }, { name: 'procedure', label: '방법', type: 'textarea' }, { name: 'expected', label: '기대 결과', type: 'textarea' }, { name: 'required', label: '인수에 필수', type: 'check', value: true }]} onSubmit={(v) => send('POST', `${base}/tests`, link(v))} />}>
      {d.tests.length ? <div className="list">{d.tests.map((t) => { const last = t.results[0]; return (
        <div key={t.id}><span className="grow"><b>{t.title}</b><small>{t.required ? '필수' : '선택'}{t.requirement_id && `, ${d.requirements.find((r) => r.id === t.requirement_id)?.title}`}</small>{t.expected && <small>기대: {t.expected}</small>}{last?.actual && <span className="sub">실제: {last.actual}</span>}{last?.evidence && <small>증거: {last.evidence}</small>}
          {t.results.length > 1 && <details><summary>이전 결과 {t.results.length - 1}건</summary><ul className="tight">{t.results.slice(1).map((r) => <li key={r.id}><small>{dayTime(r.created_at)} {r.result === 'pass' ? '통과' : '실패'} {r.actual}</small></li>)}</ul></details>}</span>
          {last ? <Chip tone={last.result === 'pass' ? 'ok' : 'bad'} icon={last.result === 'pass' ? <Check size={13} /> : <X size={13} />}>{last.result === 'pass' ? '통과' : '실패'}</Chip> : <Chip>검증 전</Chip>}
          {!d.readonly && <FormButton className="btn small" label="결과 기록" title={t.title} fields={[{ name: 'result', label: '결과', type: 'select', options: { pass: '통과', fail: '실패' } }, { name: 'reviewer', label: '확인한 사람', value: '나', required: true }, { name: 'actual', label: '실제 결과', type: 'textarea' }, { name: 'evidence', label: '증거', type: 'textarea', hint: '파일 위치, 링크, 로그 요약. 통과로 적으려면 필요합니다.' }]} onSubmit={post(`/tests/${t.id}/results`)} />}</div>) })}</div> : <Empty>인수 기준마다 확인할 항목을 하나 이상 만드세요.</Empty>}
    </Panel>
  )
}

const GRADE: [keyof Grade, string][] = [['wrong', '판정 틀림'], ['missing', '빠진 행'], ['duplicate', '겹친 행'], ['unknown', '없는 제품'], ['invalid', '형식 오류']]
export function DeliveryTab({ d }: P) {
  const { run } = d
  const toast = useToast()
  const [facts, setFacts] = useState<string[] | null>(null)
  const [warn, setWarn] = useState(false)
  const [confirm, setConfirm] = useState(false)
  const base = `/runs/${run.id}`
  const latest = d.artifacts[0]
  const ev = d.evaluations[0]
  const solve = async (c: boolean) => {
    try {
      setFacts((await send<{ facts: string[] }>('POST', `${base}/solution`, { confirm: c })).facts)
      setWarn(false)
    } catch (e) {
      if ((e as ApiError).code === 'CONFLICT' && !c) setWarn(true)
      else toast((e as Error).message)
    }
  }
  return (
    <div className="cols2">
      <div className="stack c8">
        {run.status === 'deliver' && <Panel title="인수 확인">
          {d.gates.length ? <div className="notice warn"><AlertTriangle size={18} /><span>아직 인수할 수 없습니다. {d.gates.join(', ')}</span></div> : <p>필수 검증을 모두 통과했습니다. 인수하면 {won(run.contract_krw)}을 가상 매출로 기록합니다.</p>}
          {!d.readonly && <div className="row"><button className="btn primary" disabled={d.gates.length > 0} onClick={() => setConfirm(true)}>인수</button><FormButton label="반려" title="납품 반려" submit="반려" fields={[{ name: 'reason', label: '이유', type: 'textarea', required: true }]} onSubmit={(v) => send('POST', `${base}/status`, { to: 'develop', ...v })} /></div>}
          {confirm && <Dialog title="납품을 인수할까요?" onClose={() => setConfirm(false)}><div className="stack"><dl className="kv"><dt>프로젝트</dt><dd>{run.project_title}</dd><dt>산출물</dt><dd>{latest ? `v${latest.version} ${latest.name}` : '없음'}</dd><dt>가상 매출</dt><dd>{won(run.contract_krw)}</dd><dt>직접 작업</dt><dd>{hrs(d.metrics.direct_hours)}</dd></dl>
            <p className="sub">혼자 진행하는 실험이라 자기 검수로 기록합니다. 인수한 뒤에는 되돌릴 수 없습니다.</p><div className="row" style={{ justifyContent: 'flex-end' }}><Act className="btn primary" run={async () => { await send('POST', `${base}/accept`); setConfirm(false); toast('인수했습니다.') }}>인수 확정</Act></div></div></Dialog>}
        </Panel>}
        <Panel title="산출물" aside={!d.readonly && <div className="row"><CsvUpload path={`${base}/artifacts`} /><FormButton className="btn small" label="링크 등록" title="산출물 링크 등록" fields={[{ name: 'name', label: '이름', required: true, full: true }, { name: 'content', label: '위치', required: true, full: true, hint: '주소, 브랜치, 파일 경로' }, { name: 'note', label: '설명', type: 'textarea' }]} onSubmit={post(`${base}/artifacts`, { kind: 'reference' })} /></div>}>
          {d.artifacts.length ? <div className="list">{d.artifacts.map((a) => { const e = d.evaluations.find((x) => x.artifact_id === a.id); return <div key={a.id}><span className="grow"><b>v{a.version} {a.name}</b><small>{dayTime(a.created_at)}{a.kind === 'csv' && `, ${a.size.toLocaleString()}자`}{e && `, 자동 채점 ${e.passed ? '통과' : '실패'}`}</small>{a.reference && <span className="sub">{a.reference}</span>}</span>{a.kind === 'csv' && <a className="icon" href={`/api/artifacts/${a.id}`} aria-label={`v${a.version} 내려받기`}><Download size={18} /></a>}</div> })}</div> : <Empty>등록한 산출물이 없습니다. 새로 올릴 때마다 버전이 쌓입니다.</Empty>}</Panel>
        {d.reviews.length > 0 && <Panel title="검수 기록"><div className="list">{d.reviews.map((r) => <div key={r.id}><span className="grow"><b>{r.result === 'accepted' ? '인수' : '반려'}{r.self_review && ' (자기 검수)'}</b>{r.note && <span className="sub">{r.note}</span>}{r.amount_krw != null && <small>{won(r.amount_krw)}</small>}</span><small>{dayTime(r.created_at)}</small></div>)}</div></Panel>}
      </div>
      {d.scenario && <div className="stack c4">
        <Panel title="자동 채점">{ev ? <><Chip tone={ev.passed ? 'ok' : 'bad'} icon={ev.passed ? <Check size={13} /> : <X size={13} />}>{ev.passed ? '통과' : '실패'}</Chip>{ev.summary.error ? <p>{ev.summary.error}</p> : <dl className="kv"><dt>맞음</dt><dd>{ev.summary.correct} / {ev.summary.expected}</dd>{GRADE.map(([k, n]) => <div key={k} style={{ display: 'contents' }}><dt>{n}</dt><dd>{String(ev.summary[k])}</dd></div>)}<dt>질문으로 찾은 조건</dt><dd>{ev.summary.discovery.found} / {ev.summary.discovery.total}</dd></dl>}</> : <p className="sub">결과 CSV를 올리고 채점하면 틀린 개수만 알려줍니다.</p>}
          {!d.readonly && <Act className="btn" disabled={latest?.kind !== 'csv'} done="채점했습니다." run={() => send('POST', `${base}/evaluate`)}>최신 CSV 채점</Act>}
          <p className="sub">서식, PDF, 인쇄는 자동으로 확인하지 않습니다. 테스트 탭에서 직접 확인하세요.</p></Panel>
        <Panel title="받은 자료"><div className="list">{d.scenario.files.map((f) => <a key={f.name} href={`/api/runs/${run.id}/files/${f.name}`}><span className="grow"><b>{f.name}</b><small>{f.note}</small></span><Download size={18} aria-hidden="true" /></a>)}</div></Panel>
        <Panel title="제출 형식"><p className="sub">{d.scenario.submission}</p></Panel>
        {!run.is_demo && <Panel title="해설"><p className="sub">고객이 묻지 않으면 말하지 않은 조건입니다.</p>{facts ? <ul className="tight">{facts.map((f) => <li key={f}>{f}</li>)}</ul> : <Act className="btn" run={() => solve(false)}>해설 보기</Act>}</Panel>}
        {warn && <Dialog title="지금 해설을 볼까요?" onClose={() => setWarn(false)}><div className="stack"><p>아직 끝나지 않은 실행입니다. 해설을 열면 비블라인드로 바뀌고 절감시간 비교에서 빠집니다.</p><div className="row" style={{ justifyContent: 'flex-end' }}><Act className="btn danger" run={() => solve(true)}>비교에서 빼고 보기</Act></div></div></Dialog>}
      </div>}
    </div>
  )
}
function CsvUpload({ path }: { path: string }) {
  const ref = useRef<HTMLInputElement>(null)
  const toast = useToast()
  return <><button type="button" className="btn small" onClick={() => ref.current?.click()}>CSV 올리기</button><input ref={ref} type="file" accept=".csv,text/csv" hidden aria-label="CSV 파일" onChange={async (e) => {
    const f = e.target.files?.[0]
    e.target.value = ''
    if (!f) return
    try {
      await send('POST', path, { name: f.name, kind: 'csv', content: await f.text() })
      toast('올렸습니다.')
    } catch (x) {
      toast((x as Error).message)
    }
  }} /></>
}

export const costFields = (c?: Cost): FieldDef[] => [
  { name: 'category', label: '종류', type: 'select', options: COST, value: c?.category ?? 'metered' }, { name: 'basis', label: '근거', type: 'select', options: { actual: '실제 청구', estimate: '추정' }, value: c?.basis }, { name: 'incurred_on', label: '날짜', type: 'date', required: true, value: c?.incurred_on ?? ymd() },
  { name: 'amount_krw', label: '금액(원)', type: 'number', step: '1', value: c?.amount_krw, hint: '모르면 비워 두세요. 0원으로 계산하지 않습니다.' }, { name: 'currency', label: '원래 통화', value: c?.currency ?? 'KRW', required: true }, { name: 'amount_original', label: '원래 금액', type: 'number', value: c?.amount_original },
  { name: 'fx_rate', label: '적용 환율', type: 'number', value: c?.fx_rate }, { name: 'fx_date', label: '환율 날짜', type: 'date', value: c?.fx_date }, { name: 'vendor', label: '거래처', value: c?.vendor }, { name: 'vat_krw', label: '그중 부가세(원)', type: 'number', step: '1', value: c?.vat_krw, hint: '증빙에 적힌 금액. 모르면 비워 두세요.' },
  { name: 'receipt', label: '증빙', type: 'select', options: RECEIPT, value: c?.receipt }, { name: 'evidence', label: '증빙 위치', value: c?.evidence, hint: '파일 이름이나 주소' }, { name: 'note', label: '내용', full: true, value: c?.note },
]
const timeBody = (v: Values, run_id: number) => ({ ...v, run_id, started_at: fromLocal(String(v.started_at)), ended_at: fromLocal(String(v.ended_at)) })

export function ProfitTab({ d }: P) {
  const { run, metrics: m, saving } = d
  const base = `/runs/${run.id}`
  const editable = !run.is_demo && (!d.readonly || CLOSED.includes(run.status))
  const time = (e?: TimeEntry): FieldDef[] => [{ name: 'category', label: '한 일', type: 'select', options: CATEGORY, value: e?.category ?? 'build' }, { name: 'note', label: '메모', value: e?.note }, { name: 'started_at', label: '시작', type: 'datetime-local', required: true, value: e ? toLocal(e.started_at) : recentHour() },
    { name: 'ended_at', label: '종료', type: 'datetime-local', required: true, value: toLocal(e?.ended_at ?? new Date().toISOString()) }, { name: 'reason', label: e ? '고치는 이유' : '나중에 적는 이유', required: true, full: true, hint: '이전 값과 함께 이력에 남습니다.' }]
  return (
    <>
      <Panel><dl className="facts">
        {run.kind !== 'internal' && <div><dt>계약 금액{CLOSED.includes(run.status) ? '' : ' (인수 전)'}</dt><dd>{won(run.contract_krw)}</dd></div>}
        <div><dt>직접 작업</dt><dd>{hrs(m.direct_hours)}<small>{run.target_hours ? `목표 ${hrs(run.target_hours)}` : '목표 없음'}</small></dd></div>
        {run.kind !== 'internal' && <div><dt>직접시간당 매출</dt><dd>{m.hourly_krw ? won(m.hourly_krw) : '미산정'}<small>{m.hourly_krw ? '비용과 세금을 빼지 않음' : m.direct_hours ? '인수하면 계산' : '기록한 시간이 없음'}</small></dd></div>}
        <div><dt>비용</dt><dd>{m.cost_count ? won(m.cost_actual + m.cost_estimate) : '기록 없음'}<small>{m.cost_count ? `실제 ${won(m.cost_actual)}, 추정 ${won(m.cost_estimate)}${m.cost_unknown ? `, 미확인 ${m.cost_unknown}건` : ''}` : run.budget_krw != null ? `예산 ${won(run.budget_krw)}` : ''}</small></dd></div>
        <div><dt>절감 시간</dt><dd>{saving.hours == null ? '비교 대기' : signedHrs(saving.hours).replace('+', '')}<small>{saving.reason || (saving.hours! < 0 ? '비교 기준보다 오래 걸림' : '비교 기준보다 줄어든 직접시간')}</small></dd></div>
        <div><dt>에이전트 실행</dt><dd>{hrs(m.agent_hours)}<small>병렬 실행은 각각 더함</small></dd></div></dl>
        {!run.is_demo && d.peers.length > 0 && <div className="row"><FormButton className="btn small" label="비교 기준 정하기" title="비교 기준" fields={[{ name: 'baseline_run_id', label: '기준 실행', type: 'select', options: [['', '없음'], ...d.peers.map((p) => [String(p.id), `${p.project_title} · ${p.label}`] as [string, string])], value: run.baseline_run_id, full: true }]} onSubmit={(v) => send('PATCH', base, { baseline_run_id: v.baseline_run_id ? Number(v.baseline_run_id) : null })} />
          {run.baseline_run_id && <Link className="btn small" to={`/benchmarks?ids=${run.baseline_run_id},${run.id}`}>나란히 비교</Link>}
          {run.kind === 'simulation' && ['accepted', 'retro'].includes(run.status) && (run.representative ? <small>월 가상 매출에 넣는 대표 실행입니다.</small> : <Act className="btn small" done="대표 실행으로 정했습니다." run={() => send('PATCH', base, { representative: true })}>대표 실행으로 정하기</Act>)}</div>}
      </Panel>
      <div className="cols2">
        <div className="c6"><Panel title="직접 작업시간" aside={editable && <FormButton className="btn small" label="지난 시간 추가" title="지난 작업시간 추가" fields={() => time()} onSubmit={(v) => send('POST', '/time', timeBody(v, run.id))} />}>
          {Object.keys(m.by_category).length > 0 && <p className="sub">{Object.entries(m.by_category).map(([k, v]) => `${CATEGORY[k]} ${hrs(v)}`).join(', ')}</p>}
          {d.times.length ? <div className="list">{d.times.map((e) => <div key={e.id}><span className="grow"><b>{CATEGORY[e.category]}{e.ended_at ? ` ${hrs((Date.parse(e.ended_at) - Date.parse(e.started_at)) / 3600_000)}` : ' 진행 중'}</b><small>{dayTime(e.started_at)}{e.ended_at && `~${clock(e.ended_at)}`}{e.manual && ', 직접 입력'}{e.note && `, ${e.note}`}</small></span>{editable && e.ended_at && <FormButton className="btn small" label="수정" title="작업시간 수정" fields={() => time(e)} onSubmit={(v) => send('PATCH', `/time/${e.id}`, timeBody(v, run.id))} />}</div>)}</div> : <Empty>기록한 시간이 없습니다.</Empty>}</Panel></div>
        <div className="c6"><Panel title="비용" aside={editable && <FormButton className="btn small" label="비용 추가" title="비용 추가" fields={() => costFields()} onSubmit={post(`${base}/costs`)} />}>
          {d.costs.length ? <div className="list">{d.costs.map((c) => <div key={c.id}><span className="grow"><b>{COST[c.category]}</b><small>{day(c.incurred_on)}, {c.basis === 'actual' ? '실제' : '추정'}{c.currency !== 'KRW' && `, ${c.currency} ${c.amount_original} × ${c.fx_rate}`}{(c.note || c.evidence) && `, ${c.note || c.evidence}`}</small></span><b className="num">{c.amount_krw == null ? '금액 미확인' : won(c.amount_krw)}</b>{editable && <FormButton className="btn small" label="수정" title="비용 수정" fields={() => costFields(c)} onSubmit={patch(`/costs/${c.id}`)} />}</div>)}</div> : <Empty>기록한 비용이 없습니다. 없는 비용을 0원으로 보지 않습니다.</Empty>}</Panel></div>
      </div>
    </>
  )
}

const RETRO = [['well', '잘된 점'], ['wrong', '예상과 달랐던 점'], ['next', '다음에 바꿀 점']]
export function RetroTab({ d }: P) {
  const { run, metrics: m } = d
  if (!CLOSED.includes(run.status)) return <Empty>실행이 끝난 뒤에 적습니다. 그 전에는 결정과 활동 기록이 쌓입니다.</Empty>
  return (
    <Panel title="회고" aside={!run.is_demo && <FormButton className="btn small" label={Object.keys(run.retro).length ? '고치기' : '회고 쓰기'} title="회고" fields={RETRO.map(([name, label]) => ({ name, label, type: 'textarea', value: run.retro[name] }))} onSubmit={(v) => send('PATCH', `/runs/${run.id}`, { retro: v })} />}>
      <p className="sub">예상 {hrs(run.target_hours)}, 실제 {hrs(m.direct_hours)}. 재작업 {hrs(m.by_category.rework ?? 0)}. 변경 합의 {d.changes.filter((c) => c.status === 'agreed').length}건.</p>
      {RETRO.map(([k, n]) => run.retro[k] && <div key={k} className="tight"><h3>{n}</h3><p className="pre">{run.retro[k]}</p></div>)}
    </Panel>
  )
}
