import { useEffect } from 'react'
import { Link, useSearchParams } from 'react-router'
import { send, useApi } from '../api'
import { day, dayTime } from '../format'
import type { InboxItem } from '../types'
import { Act, Empty, FormButton, Loaded } from '../ui'
import { ChangeDecision, termsOf } from './Decide'
import { inboxKey, inboxTitle } from './Home'

export default function InboxPage() {
  const state = useApi<InboxItem[]>('/inbox')
  const [q] = useSearchParams()
  const open = q.get('open')
  const ready = !!state.data
  useEffect(() => { if (open && ready) document.getElementById(open)?.scrollIntoView({ block: 'start' }) }, [open, ready])
  return (
    <>
      <div className="head"><h1>받은 요청</h1></div>
      <Loaded state={state}>{(rows) => rows.length ? <div className="stack" style={{ maxWidth: 820 }}>{rows.map((x) => (
        <article className="panel" key={inboxKey(x)} id={inboxKey(x)} style={{ scrollMarginTop: 16 }}>
          <div className="tight"><h2>{inboxTitle(x)}</h2><small>{x.type === 'proposal' ? `${x.project_title}, ${x.actor} 작성, ${dayTime(x.created_at)}` : <Link to={`/projects/${x.project_id}?run=${x.type === 'change' ? `${x.run_id}&tab=requirements` : `${x.id}&tab=delivery`}`}>{x.project_title}</Link>}</small></div>
          {x.type === 'change' && <ChangeDecision c={x} now={termsOf(x)} disabled={x.paused} />}
          {x.type === 'acceptance' && <><p>{x.gates.length ? '아직 채우지 못한 조건이 있습니다.' : '인수 조건을 모두 채웠습니다.'} 마감 {day(x.due_at)}</p>{x.gates.length > 0 && <ul className="tight sub">{x.gates.map((g) => <li key={g}>{g}</li>)}</ul>}
            <div className="row"><Link className="btn primary" to={`/projects/${x.project_id}?run=${x.id}&tab=delivery`}>납품 확인</Link></div></>}
          {x.type === 'proposal' && <Proposal x={x} />}
        </article>))}</div> : <Empty>지금 결정할 일이 없습니다. 고객의 변경 요청, 인수 확인, 에이전트가 ThinkLayer에 올린 제안이 여기에 모입니다.</Empty>}</Loaded>
    </>
  )
}

function Proposal({ x }: { x: InboxItem & { type: 'proposal' } }) {
  const body = { workspace: x.workspace, project: x.project, key: x.key, revision: x.revision }
  return (
    <>
      <div className="diff">{x.current_content != null && <div><small>지금 확정된 내용</small><p className="pre">{x.current_content}</p></div>}
        <div><small>{x.action === 'retire' ? '폐기 제안' : '제안한 내용'}</small><p className="pre">{x.content}</p></div></div>
      {x.rationale && <p><b>이유</b> {x.rationale}</p>}
      {x.alternatives?.length > 0 && <p className="sub"><b>검토한 대안</b> {x.alternatives.join(', ')}</p>}
      {x.source && <p className="sub"><b>출처</b> {x.source}</p>}
      <div className="row"><Act className="btn primary" done="확정했습니다." run={() => send('POST', '/proposals/decision', { ...body, approve: true })}>이 내용으로 확정</Act>
        <FormButton label="돌려보내기" title="제안 돌려보내기" submit="돌려보내기" done="이유를 남기고 돌려보냈습니다." fields={[{ name: 'reason', label: '이유', type: 'textarea', required: true, hint: '다음에 에이전트가 읽습니다.' }]} onSubmit={(v) => send('POST', '/proposals/decision', { ...body, approve: false, ...v })} /></div>
    </>
  )
}
