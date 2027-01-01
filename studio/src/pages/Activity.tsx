import { AlertTriangle, ArrowRight, Check, Play } from 'lucide-react'
import { send } from '../api'
import { AGENT, AGENT_RESULT, clock, dayTime, ENGINE_STATUS, hrs } from '../format'
import { useSession } from '../shell'
import type { Collected, Detail } from '../types'
import { Chip, Empty, FormButton } from '../ui'

export const ResultChip = ({ result }: { result: string }) => {
  const [tone, Icon] = result === 'done' ? ['ok', Check] as const : result === 'handed_off' ? ['info', ArrowRight] as const : result === 'running' || result === 'open' ? ['info', Play] as const : ['warn', AlertTriangle] as const
  return <Chip tone={tone} icon={<Icon size={13} />}>{AGENT_RESULT[result]}</Chip>
}

/** 어느 ThinkLayer 프로젝트의 실행을 이 프로젝트에 모을지 고른다. */
export function LinkEngine({ d }: { d: Detail }) {
  const { engine_projects } = useSession()
  if (d.run.kind !== 'internal' || d.run.is_demo || !engine_projects.length) return null
  return <FormButton className="btn small" label={d.run.engine_key ? '연결 변경' : 'ThinkLayer 연결'} title="ThinkLayer 프로젝트 연결"
    fields={() => [{ name: 'engine_key', label: 'ThinkLayer 프로젝트', type: 'select', full: true, value: d.run.engine_key ?? engine_projects[0].key, options: [['', '연결하지 않음'], ...engine_projects.map((p) => [p.key, p.name] as [string, string])], hint: '지난 실행도 함께 모읍니다.' }]}
    onSubmit={(v) => send('PATCH', `/projects/${d.run.project_id}`, v)} />
}

export function Activity({ d }: { d: Detail }) {
  if (!d.run.engine_key) return <Empty>ThinkLayer 프로젝트를 연결하면 Claude Code와 Codex의 실행을 자동으로 모읍니다.</Empty>
  if (!d.collected.length) return <Empty>모은 실행이 없습니다. 에이전트가 ThinkLayer에 실행을 기록하면 30초 안에 나옵니다.</Empty>
  return <div className="list">{d.collected.map((s) => <Row key={`${s.agent}-${s.session_id}`} s={s} />)}</div>
}

const SHOWN = 2

/** 다른 에이전트나 사람이 확인한 결과. 이어서 한 실행이 있으면 마지막 실행만 확인하면 된다. */
function review(r: Collected['records'][number]) {
  if (r.review) return <small className={r.review === 'passed' ? undefined : 'bad'}>교차 검증 {r.review === 'passed' ? '통과' : '문제 발견'} · {AGENT[r.reviewed_by!] ?? r.reviewed_by} · {r.review_title}</small>
  return !r.continued && (r.status === 'succeeded' || r.status === 'unverified') ? <small>교차 검증 전</small> : null
}

function Row({ s }: { s: Collected }) {
  const records = [...s.records].reverse()
  const rest = records.slice(SHOWN)
  const line = (r: Collected['records'][number]) => (
    <span key={r.id} className="record"><b>{r.goal}</b><small>실행 {r.id} · {ENGINE_STATUS[r.status]}{r.summary && ` · ${r.summary}`}</small>{r.next_step && !r.continued && <small>다음: {r.next_step}</small>}{review(r)}</span>
  )
  return (
    <div><span className="grow">
      <small>{AGENT[s.agent] ?? s.agent}{s.model && ` · ${s.model}`} · {dayTime(s.started_at)}~{clock(s.ended_at)} · 작업 {hrs(s.hours)}</small>
      {records.length ? records.slice(0, SHOWN).map(line) : <b>ThinkLayer에 기록하지 않은 대화</b>}
      {rest.length > 0 && <details><summary>이전 실행 {rest.length}건</summary>{rest.map(line)}</details>}
    </span><ResultChip result={s.result} /></div>
  )
}
