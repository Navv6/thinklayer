import { useState } from 'react'
import { send, useApi } from '../api'
import { FormButton, Loaded } from '../ui'

interface Attempt {
  project: string; requirement: string; revision: number; task_ref: string; dispatch_ref: string
  attempt: number; action: string; seconds: number; budget: number; elapsed: number; cost?: number
  stale: boolean; status: string; summary: string; next_step: string
  tests: {id: number; title: string; outcome: string; artifact?: string}[]
}

export function Trace({ run, task, editable }: { run: number; task: number; editable: boolean }) {
  const [open, setOpen] = useState(false)
  const path = `/runs/${run}/tasks/${task}/trace`
  const state = useApi<{ attempts: Attempt[]; spent: number; elapsed: number; limited: boolean }>(open ? path : null)
  return <details onToggle={e => setOpen(e.currentTarget.open)}>
    <summary>Orca 실행 이력</summary>
    {open && <Loaded state={state}>{report => {
      const last = report.attempts.at(-1)
      const active = last?.action === 'attach'
      return <div className="tight">
        <div className="row">시도 {report.attempts.length}/3
          <button className="link" onClick={state.reload}>새로고침</button></div>
        {last && <small>{last.project} / {last.requirement} v{last.revision} · 누적 {report.elapsed}/{last.seconds}초 · 정산 {report.spent}/{last.budget}원</small>}
        {report.limited && <p className="notice warn">한도 도달 · Orca에서 실행 상태를 확인하세요.</p>}
        {report.attempts.map(a => <div key={a.attempt} className="tight">
          <b>#{a.attempt} · {a.status} · {a.elapsed}초 · {a.cost == null ? '미정산' : a.cost + '원'}</b>
          <small>{a.task_ref} / {a.dispatch_ref}</small>
          {a.stale && <p className="notice warn">15분 이상 기록 없음 · Orca에서 중단 여부를 확인하세요.</p>}
          <p>{a.summary} {a.next_step}</p>
          {a.tests.map(t => <small key={t.id}>시험 #{t.id} · {t.title} · {t.outcome} · {t.artifact || '산출물 미기록'}</small>)}
        </div>)}
        {editable && (!active ? !report.limited && report.attempts.length < 3 &&
          <FormButton label="기존 실행 연결" title="Orca 실행 연결" fields={[
            {name:'attempt', label:'ThinkLayer 실행 번호', type:'number', required:true, min:1},
            {name:'project', label:'ThinkLayer 프로젝트 키', required:true, value:last?.project},
            {name:'requirement', label:'승인 요구사항 키', required:true, value:last?.requirement},
            {name:'revision', label:'승인 버전', type:'number', min:1, required:true, value:last?.revision},
            {name:'seconds', label:'누적 한도(초)', type:'number', min:1, required:true, value:last?.seconds},
            {name:'budget', label:'누적 한도(원)', type:'number', min:1, required:true, value:last?.budget},
          ]} onSubmit={v => send('POST', path, {...v, action:'attach'})} />
          : last.status !== 'running' && <div className="row">
            {(last.status === 'succeeded' ? ['apply','close'] : ['close']).map(action => {
              const label = action === 'apply' ? '검증 결과 반영' : '미완료로 정산'
              return <FormButton key={action} label={label} title={label}
                fields={[{name:'cost',label:'이번 시도 비용(원)',type:'number',min:0,required:true}]}
                onSubmit={v => send('POST',path,{action,attempt:last.attempt,cost:v.cost})} />
            })}
          </div>)}
      </div>
    }}</Loaded>}
  </details>
}
