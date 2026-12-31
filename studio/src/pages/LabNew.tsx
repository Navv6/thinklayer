import { useRef, useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router'
import { send, useApi } from '../api'
import { ENV, hrs, won } from '../format'
import { useSession } from '../shell'
import type { Scenario } from '../types'
import { Empty, Field, Loaded, read, type FieldDef, type Values } from '../ui'

const STEPS = ['과제와 고객', '환경과 예산', '확인']
export default function LabNew() {
  const { settings } = useSession()
  const state = useApi<Scenario[]>(settings.simulation_enabled ? '/scenarios' : null)
  if (!settings.simulation_enabled) return <Empty action={<Link className="btn" to="/settings">설정 열기</Link>}>모의 외주를 시작하려면 설정에서 실험을 켜세요.</Empty>
  return <><div className="head"><h1>모의 외주 시작</h1></div><Loaded state={state}>{(s) => <Wizard all={s} />}</Loaded></>
}

function Wizard({ all }: { all: Scenario[] }) {
  const go = useNavigate()
  const [step, setStep] = useState(0)
  const [key, setKey] = useState(all[0].key)
  const [persona, setPersona] = useState(all[0].personas[0].key)
  const s = all.find((x) => x.key === key)
  const [v, setV] = useState<Values>({})
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const form = useRef<HTMLFormElement>(null)
  const custom = !s
  const fields: FieldDef[] = [
    { name: 'title', label: '프로젝트 이름', required: true, full: true, value: v.title ?? s?.title }, { name: 'env', label: '작업 환경', type: 'select', options: ENV, value: v.env ?? 'manual', hint: '나중에 이 값으로 비교합니다.' }, { name: 'model', label: '모델', value: v.model },
    ...(custom ? [{ name: 'contract_krw', label: '가상 계약 금액(원)', type: 'number', step: '1', required: true, value: v.contract_krw } as FieldDef, { name: 'duration_days', label: '기간(일)', type: 'number', min: 1, step: '1', required: true, value: v.duration_days } as FieldDef] : [{ name: 'seed', label: '데이터 번호', type: 'number', min: 1, step: '1', required: true, value: v.seed ?? 1, hint: '번호가 같으면 측정값도 같습니다.' } as FieldDef]),
    { name: 'target_hours', label: '목표 직접시간', type: 'number', required: true, value: v.target_hours ?? s?.target_hours }, { name: 'cap_hours', label: '상한 직접시간', type: 'number', value: v.cap_hours ?? s?.cap_hours }, { name: 'budget_krw', label: '비용 예산(원)', type: 'number', step: '1', value: v.budget_krw },
  ]
  const save = () => { if (form.current && step === 1) setV(read(form.current, fields)) }
  const next = async (e: FormEvent) => {
    e.preventDefault()
    save()
    if (step < 2) return setStep(step + 1)
    setBusy(true)
    setError('')
    const { model, ...rest } = v
    try {
      const r = await send<{ project_id: number; run_id: number }>('POST', '/projects', { ...rest, kind: 'simulation', conditions: model ? { 모델: model } : {}, ...(s ? { customer_mode: 'scenario', scenario_key: s.key, persona } : { customer_mode: 'none' }) })
      go(`/projects/${r.project_id}?run=${r.run_id}&tab=${s ? 'chat' : 'overview'}`)
    } catch (x) {
      setError((x as Error).message)
      setBusy(false)
    }
  }
  return (
    <form ref={form} className="stack" style={{ maxWidth: 760 }} onSubmit={next}>
      <ol className="steps">{STEPS.map((n, i) => <li key={n} aria-current={i === step ? 'step' : undefined}>{i + 1}. {n}</li>)}</ol>
      <section className="panel">
        {step === 0 && <><div className="pick" role="radiogroup" aria-label="과제">{all.map((x) => <label key={x.key}><input type="radio" name="scenario" checked={key === x.key} onChange={() => { setKey(x.key); setV({}) }} /><span><b>{x.title}</b><span className="sub">{x.summary}</span><small>{x.source_note} 답이 공개된 연습용 과제입니다.</small></span></label>)}
          <label><input type="radio" name="scenario" checked={custom} onChange={() => { setKey(''); setV({}) }} /><span><b>직접 정한 과제</b><span className="sub">가상 고객과 자동 채점 없이 내가 정한 조건으로 진행합니다.</span></span></label></div>
          {s && <><h2>고객 유형</h2><div className="pick" role="radiogroup" aria-label="고객 유형">{s.personas.map((p) => <label key={p.key}><input type="radio" name="persona" checked={persona === p.key} onChange={() => setPersona(p.key)} /><span><b>{p.name}</b><span className="sub">{p.note}</span></span></label>)}</div></>}</>}
        {step === 1 && <div className="fields">{fields.map((f) => <Field key={f.name} f={f} />)}</div>}
        {step === 2 && <><dl className="kv"><dt>과제</dt><dd>{String(v.title)}</dd><dt>고객</dt><dd>{s ? s.personas.find((p) => p.key === persona)?.name : '없음'}</dd><dt>계약</dt><dd>{won(s ? s.contract_krw : Number(v.contract_krw))}, {s ? s.duration_days : String(v.duration_days)}일</dd><dt>환경</dt><dd>{ENV[String(v.env)]}{v.model && `, ${v.model}`}</dd><dt>목표 / 상한</dt><dd>{hrs(Number(v.target_hours))} / {v.cap_hours == null ? '없음' : hrs(Number(v.cap_hours))}</dd><dt>비용 예산</dt><dd>{won(v.budget_krw as number | null)}</dd></dl><p className="sub">금액과 매출은 모두 가상입니다. 실제 고객에게 연락하지 않습니다.</p></>}
        {error && <p className="notice bad" role="alert">{error}</p>}
        <div className="row" style={{ justifyContent: 'flex-end' }}>{step > 0 && <button type="button" className="btn" onClick={() => { save(); setStep(step - 1) }}>이전</button>}<button className="btn primary" disabled={busy}>{step < 2 ? '다음' : '시작'}</button></div>
      </section>
    </form>
  )
}
