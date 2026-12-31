import { AlertTriangle } from 'lucide-react'
import { useState } from 'react'
import { send } from '../api'
import { day, hrs, signedHrs, signedWon, won } from '../format'
import type { Change, InboxItem } from '../types'
import { ChangeChip, Dialog, Form, FormButton, useToast } from '../ui'

export interface Terms { contract_krw: number | null; target_hours: number | null; due_at: string | null; scenario: boolean; virtual_day: number }
const shift = (s: string, n: number) => new Date(Date.parse(s) + n * 86_400_000).toISOString()

/** 승인 전에 금액, 시간, 기한이 지금과 어떻게 달라지는지 다시 보여준다. */
export function ChangeDecision({ c, now, disabled }: { c: Change; now: Terms; disabled?: boolean }) {
  const [ask, set] = useState<{ delta_krw: number; delta_hours: number; delta_days: number } | null>(null)
  const toast = useToast()
  const url = `/changes/${c.id}/decision`
  const open = !['agreed', 'rejected'].includes(c.status)
  const diff = (d: { delta_krw: number; delta_hours: number; delta_days: number }) => (
    <div className="delta">
      <span>금액</span><b>{signedWon(d.delta_krw)}</b><span>합의 후</span><span>{won((now.contract_krw ?? 0) + d.delta_krw)}</span>
      <span>예상 시간</span><b>{signedHrs(d.delta_hours)}</b><span>목표 시간</span><span>{now.target_hours == null ? '미정' : hrs(now.target_hours + d.delta_hours)}</span>
      <span>기한</span><b>{d.delta_days ? `${d.delta_days > 0 ? '+' : ''}${d.delta_days}일` : '그대로'}</b><span>마감</span><span>{now.due_at ? day(shift(now.due_at, d.delta_days)) : '없음'}</span>
    </div>)
  return (
    <div className="stack">
      <div className="row"><ChangeChip status={c.status} />{open && c.expires_vday != null && <small>{c.expires_vday}일차까지 유효, 지금 {now.virtual_day}일차</small>}{c.expires_at && open && <small>{day(c.expires_at)}까지 유효</small>}</div>
      {c.body && <p className="pre">{c.body}</p>}
      {diff(c)}
      {c.reason && <p className="sub">이유: {c.reason}</p>}
      {open && !disabled && <div className="row">
        {c.status === 'expired' ? <FormButton className="btn primary" label="다시 열기" title="기한이 지난 요청 다시 열기" submit="다시 열기" fields={[]} onSubmit={() => send('POST', url, { decision: 'reopen', revision: c.revision })} /> : c.status !== 'quoted' && (
          <FormButton className="btn primary" label="조건 확인하고 합의" title={c.title} submit="다음: 변화 확인" done="바뀌는 조건을 확인하세요." fields={[
            { name: 'delta_krw', label: '추가 금액(원)', type: 'number', value: c.delta_krw, required: true, min: -1e12, step: '1' }, { name: 'delta_hours', label: '추가 시간', type: 'number', value: c.delta_hours, required: true, min: -10000 },
            { name: 'delta_days', label: '기한 연장(일)', type: 'number', value: c.delta_days, required: true, min: -3650, step: '1' }]}
            onSubmit={async (v) => set(v as unknown as { delta_krw: number; delta_hours: number; delta_days: number })} />)}
        {c.status !== 'expired' && c.status !== 'quoted' && c.status !== 'held' && <FormButton label="보류" title="변경 요청 보류" submit="보류" fields={[{ name: 'reason', label: '이유', type: 'textarea', required: true }]} onSubmit={(v) => send('POST', url, { decision: 'hold', revision: c.revision, ...v })} />}
        <FormButton className="btn danger" label="거절" title="변경 요청 거절" submit="거절" fields={[{ name: 'reason', label: '이유', type: 'textarea', required: true }]} onSubmit={(v) => send('POST', url, { decision: 'reject', revision: c.revision, ...v })} />
      </div>}
      {ask && <Dialog title="이 조건으로 합의할까요?" onClose={() => set(null)}>
        <Form fields={[]} submit={now.scenario ? '고객에게 보내기' : '합의'} onSubmit={async () => {
          const r = await send<{ status: string; customer: string | null }>('POST', url, { decision: 'agree', revision: c.revision, ...ask })
          set(null)
          toast(r.status === 'agreed' ? '합의했습니다. 기준선과 계약 조건을 바꿨습니다.' : r.customer === 'no' ? '고객이 금액을 낮춰 달라고 했습니다.' : '고객 답변을 기다립니다.')
        }}><p><b>{c.title}</b></p>{diff(ask)}{now.scenario && <p className="notice"><AlertTriangle size={18} /><span>가상 고객이 받아들여야 반영됩니다. 합의한 금액은 인수되기 전까지 매출에 더하지 않습니다.</span></p>}</Form>
      </Dialog>}
    </div>
  )
}
export const termsOf = (x: InboxItem & { type: 'change' }): Terms => ({ contract_krw: x.contract_krw, target_hours: x.target_hours, due_at: x.due_at, scenario: !!x.scenario_key, virtual_day: x.virtual_day })
