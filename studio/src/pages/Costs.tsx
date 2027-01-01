import { Download } from 'lucide-react'
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { send, useApi } from '../api'
import { COST, day, RECEIPT, won, ymd } from '../format'
import type { Cost, FixedCost, LedgerRow } from '../types'
import { Act, Bar, Chip, Dialog, Empty, FormButton, Loaded, Panel, patch, post, type FieldDef, type Values } from '../ui'
import { costFields } from './tabs'

interface Ledger { month: string; entries: LedgerRow[]; year_total: number; fixed: FixedCost[]; budget_krw: number | null }
const sum = (rows: { amount_krw: number | null }[]) => rows.reduce((a, c) => a + (c.amount_krw ?? 0), 0)
const title = (c: Cost) => c.note || COST[c.category]
const monthName = (s: string) => `${s.slice(0, 4)}년 ${Number(s.slice(5, 7))}월`

const fixedFields = (f?: FixedCost): FieldDef[] => [
  { name: 'name', label: '이름', required: true, value: f?.name, hint: '예: Claude 구독' }, { name: 'vendor', label: '거래처', value: f?.vendor, hint: '돈을 받는 회사' },
  { name: 'amount_krw', label: '월 금액(원)', type: 'number', step: '1', required: true, value: f?.amount_krw }, { name: 'pay_day', label: '결제일', type: 'number', step: '1', min: 1, required: true, value: f?.pay_day, hint: '31일이 없는 달은 말일로 기록합니다.' },
  { name: 'category', label: '종류', type: 'select', options: { subscription: COST.subscription, infra: COST.infra, other: COST.other }, value: f?.category }, { name: 'receipt', label: '증빙', type: 'select', options: RECEIPT, value: f?.receipt },
  ...(f ? [] : [{ name: 'start_month', label: '시작한 달', type: 'month', required: true, value: ymd().slice(0, 7), hint: '지난달을 고르면 그때부터 채웁니다.' } as FieldDef]),
  { name: 'vat_krw', label: '그중 부가세(원)', type: 'number', step: '1', value: f?.vat_krw, hint: '증빙에 적힌 금액. 모르면 비워 두세요.' },
  ...(f ? [{ name: 'end_month', label: '마지막 달', type: 'month', value: f.end_month?.slice(0, 7), hint: '해지했을 때만 넣습니다.' } as FieldDef] : []),
  { name: 'varies', label: '달러 결제처럼 달마다 금액이 다름 (추정으로 기록)', type: 'check', value: f?.varies },
]
const body = (v: Values, f?: FixedCost) => ({ ...v, start_month: f?.start_month ?? `${v.start_month}-01`, end_month: v.end_month ? `${v.end_month}-01` : null })

export default function Costs() {
  const [q, setQ] = useSearchParams()
  const month = q.get('month') ?? ymd().slice(0, 7)
  const state = useApi<Ledger>(`/costs?month=${month}`)
  return (
    <>
      <div className="head"><h1>비용</h1><input className="w" type="month" aria-label="월" value={month} onChange={(e) => e.target.value && setQ({ month: e.target.value }, { replace: true })} />
        <FormButton label="비용 추가" title="비용 추가" fields={() => costFields()} onSubmit={post('/costs')}><p className="sub">한 번만 나간 공통 비용을 적습니다. 매달 나가는 비용은 월 고정비에 등록하세요.</p></FormButton></div>
      <Loaded state={state}>{(d) => <Body d={d} />}</Loaded>
    </>
  )
}

function Body({ d }: { d: Ledger }) {
  const total = sum(d.entries)
  const regular = sum(d.entries.filter((c) => c.fixed_id))
  const unknown = d.entries.filter((c) => c.amount_krw == null).length
  const missing = d.entries.filter((c) => c.receipt === 'unknown').length
  const now = `${ymd().slice(0, 7)}-01`
  const live = d.fixed.filter((f) => !f.end_month || f.end_month >= now)
  const year = d.month.slice(0, 4)
  return (
    <>
      <Panel><dl className="facts">
        <div><dt>{monthName(d.month)} 비용</dt><dd>{won(total)}<small>{unknown ? `금액 미확인 ${unknown}건 제외` : `${d.entries.length}건`}</small></dd></div>
        <div><dt>고정비</dt><dd>{won(regular)}<small>그 밖의 비용 {won(total - regular)}</small></dd></div>
        <div><dt>증빙 미확인</dt><dd>{missing}건<small>{missing ? '명세서에서 수정' : '모두 확인함'}</small></dd></div>
        <div><dt>{year}년 합계</dt><dd>{won(d.year_total)}<small>1월부터 기록한 비용</small></dd></div></dl>
        {d.budget_krw != null && <div className="tight"><Bar value={total} max={d.budget_krw} tone={total > d.budget_krw ? 'over' : ''} label={`월 예산 ${won(d.budget_krw)} 중 ${won(total)}`} /><small>월 예산 {won(d.budget_krw)}{total > d.budget_krw && `, ${won(total - d.budget_krw)} 초과`}</small></div>}</Panel>
      <div className="cols2">
        <div className="stack c8"><Panel title="비용 명세서" aside={<a className="btn small" href={`/api/costs.csv?year=${year}`}><Download size={16} aria-hidden="true" />{year}년 CSV</a>}>
          {d.entries.length ? <table className="cards"><thead><tr><th>내용</th><th>증빙</th><th className="n">그중 부가세</th><th className="n">금액</th><th>관리</th></tr></thead><tbody>{d.entries.map((c) => (
            <tr key={c.id}><td><b>{title(c)}</b><br /><small>{day(c.incurred_on)}{c.vendor && ` · ${c.vendor}`} · {c.project_id ? <Link to={`/projects/${c.project_id}?run=${c.run_id}&tab=profit`}>{c.project_title}</Link> : c.fixed_id ? '고정비' : '공통'}</small></td>
              <td data-l="증빙">{c.receipt === 'unknown' ? <Chip tone="warn">{RECEIPT.unknown}</Chip> : RECEIPT[c.receipt]}</td><td className="n" data-l="그중 부가세">{c.vat_krw == null ? <span className="mute">미확인</span> : won(c.vat_krw)}</td>
              <td className="n" data-l="금액">{c.amount_krw == null ? '미확인' : won(c.amount_krw)}{c.basis === 'estimate' && <><br /><small>추정</small></>}</td>
              <td><FormButton className="btn small" label="수정" title={`${title(c)} 수정`} fields={() => costFields(c)} onSubmit={patch(`/costs/${c.id}`)} /></td></tr>))}</tbody></table>
            : <Empty>이 달에 기록한 비용이 없습니다.</Empty>}</Panel></div>
        <div className="stack c4"><Panel title="월 고정비" aside={<FormButton className="btn small" label="등록" title="월 고정비 등록" fields={() => fixedFields()} onSubmit={(v) => send('POST', '/fixed-costs', body(v))} />}>
          <p className="sub">{live.length ? <>매달 <b>{won(sum(live))}</b>. 결제일이 되면 명세서에 자동으로 기록합니다.</> : '구독료나 서버 비용을 한 번 등록하면 매달 자동으로 기록합니다.'}</p>
          {d.fixed.length > 0 && <div className="list">{d.fixed.map((f) => <Fixed key={f.id} f={f} ended={!live.includes(f)} />)}</div>}</Panel></div>
      </div>
      <p className="sub">세금은 계산하지 않습니다. 공제되는 비용인지는 신고할 때 세무사나 홈택스에서 확인하세요.</p>
    </>
  )
}

function Fixed({ f, ended }: { f: FixedCost; ended: boolean }) {
  const [asking, ask] = useState(false)
  return (
    <div><span className="grow"><b>{f.name}</b><small>{won(f.amount_krw)}{f.varies && ' (추정)'} · 매달 {f.pay_day}일{f.vendor && ` · ${f.vendor}`}</small>
      {f.end_month && <small>{monthName(f.end_month)}{ended ? '에 끝남' : '까지'}</small>}</span>
      <span className="row"><FormButton className="btn small" label="수정" title={`${f.name} 수정`} fields={() => fixedFields(f)} onSubmit={(v) => send('PUT', `/fixed-costs/${f.id}`, { ...body(v, f), note: f.note })}><p className="sub">바꾼 금액은 이번 달부터 적용합니다. 지난달 기록과 직접 고친 기록은 그대로 둡니다.</p></FormButton>
        <button type="button" className="btn small" aria-label={`${f.name} 삭제`} onClick={() => ask(true)}>삭제</button></span>
      {asking && <Dialog title={`${f.name}을(를) 삭제할까요?`} onClose={() => ask(false)}><div className="stack">
        <p>자동으로 남긴 지난달 비용 기록까지 모두 지웁니다. 되돌릴 수 없습니다.</p><p className="sub">해지한 구독이면 삭제하지 말고 수정에서 마지막 달을 넣으세요.</p>
        <div className="row" style={{ justifyContent: 'flex-end' }}><button type="button" className="btn" onClick={() => ask(false)}>취소</button><Act className="btn danger" done="월 고정비를 삭제했습니다." run={() => send('DELETE', `/fixed-costs/${f.id}`)}>삭제</Act></div></div></Dialog>}</div>
  )
}
