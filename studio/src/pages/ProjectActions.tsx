import { useState } from 'react'
import { api, refresh, send, useApi } from '../api'
import { Act, Dialog, FormButton, Loaded } from '../ui'

interface Contents { runs: number; tasks: number; times: number; costs: number; artifacts: number }

/** 프로젝트 이름과 목표를 고치거나 통째로 지운다. 지우면 되돌릴 수 없어 사라질 기록을 먼저 보여준다. */
export default function ProjectActions({ id, title, goal, gone = refresh }: { id: number; title: string; goal: string; gone?: () => void }) {
  const [asking, ask] = useState(false)
  return (
    <div className="row">
      <FormButton className="btn small" label="수정" title="프로젝트 수정" fields={() => [{ name: 'title', label: '이름', required: true, full: true, value: title }, { name: 'goal', label: '목표', type: 'textarea', value: goal }]}
        onSubmit={(v) => send('PATCH', `/projects/${id}`, v)} />
      <button type="button" className="btn small" onClick={() => ask(true)}>삭제</button>
      {asking && <Dialog title="프로젝트를 삭제할까요?" onClose={() => ask(false)}><Confirm id={id} title={title} close={() => ask(false)} gone={gone} /></Dialog>}
    </div>
  )
}

function Confirm({ id, title, close, gone }: { id: number; title: string; close: () => void; gone: () => void }) {
  const state = useApi<Contents>(`/projects/${id}/contents`)
  return <Loaded state={state}>{(c) => {
    const lost = ([['실행', c.runs], ['작업', c.tasks], ['시간 기록', c.times], ['비용', c.costs], ['산출물', c.artifacts]] as const).filter(([, n]) => n)
    return (
      <div className="stack">
        <p><b>{title}</b>에 딸린 {lost.map(([k, n]) => `${k} ${n}건`).join(', ')}이 함께 지워집니다. 되돌릴 수 없습니다.</p>
        <p className="sub">기록을 남기고 싶으면 삭제 대신 프로젝트 화면의 ‘그만두기’를 쓰세요.</p>
        <div className="row" style={{ justifyContent: 'flex-end' }}>
          <a className="btn" href="/api/backup">먼저 백업</a><button type="button" className="btn" onClick={close}>취소</button>
          <Act className="btn danger" done="프로젝트를 삭제했습니다." run={async () => { await del(id); close(); gone() }}>삭제</Act>
        </div>
      </div>)
  }}</Loaded>
}
// 지운 프로젝트를 다시 읽지 않게 새로고침은 화면을 옮긴 뒤에 한다
const del = (id: number) => api('DELETE', `/projects/${id}`)
