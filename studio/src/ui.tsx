import { AlertTriangle, Check, Clock, Pause, Play, RefreshCw, X } from 'lucide-react'
import { createContext, useContext, useEffect, useId, useLayoutEffect, useRef, useState, useSyncExternalStore, type FormEvent, type ReactNode } from 'react'
import { ApiError, send } from './api'
import { CHANGE, STATUS } from './format'

// --- 상태 표시: 색만으로 구분하지 않도록 아이콘과 이름을 항상 함께 쓴다 ---

type Tone = 'ok' | 'info' | 'warn' | 'bad' | 'mute'
export const Chip = ({ tone = 'mute', icon, children }: { tone?: Tone; icon?: ReactNode; children: ReactNode }) => (
  <span className={`chip ${tone}`}>{icon}{children}</span>
)
const TONE: Record<string, Tone> = { develop: 'ok', verify: 'info', deliver: 'info', done: 'ok', accepted: 'ok', retro: 'ok', lost: 'mute', stopped: 'mute' }
export const StatusChip = ({ status, paused }: { status: string; paused?: boolean }) =>
  paused ? <Chip tone="warn" icon={<Pause size={13} />}>일시정지</Chip> : (
    <Chip tone={TONE[status] ?? 'mute'} icon={['done', 'accepted', 'retro'].includes(status) ? <Check size={13} /> : ['lost', 'stopped'].includes(status) ? <X size={13} /> : status === 'develop' ? <Play size={12} /> : <Clock size={13} />}>
      {STATUS[status]}
    </Chip>
  )
export const ChangeChip = ({ status }: { status: string }) => (
  <Chip tone={status === 'agreed' ? 'ok' : status === 'rejected' ? 'mute' : status === 'expired' ? 'bad' : status === 'quoted' ? 'info' : 'warn'}
    icon={status === 'agreed' ? <Check size={13} /> : status === 'rejected' ? <X size={13} /> : <Clock size={13} />}>{CHANGE[status]}</Chip>
)
export const Risk = ({ items }: { items: string[] }) => items.map((r) => <Chip key={r} tone={/초과|지남/.test(r) ? 'bad' : 'warn'} icon={<AlertTriangle size={13} />}>{r}</Chip>)

export const Panel = ({ title, aside, children, className = '' }: { title?: ReactNode; aside?: ReactNode; children: ReactNode; className?: string }) => (
  <section className={`panel ${className}`}>
    {title && <header><h2>{title}</h2>{aside}</header>}
    {children}
  </section>
)
export const Empty = ({ children, action }: { children: ReactNode; action?: ReactNode }) => <div className="empty"><p>{children}</p>{action}</div>

/** 처음 불러오는 중, 오류, 연결 끊김을 구분한다. 이미 보던 내용이 있으면 지우지 않는다. */
export function Loaded<T>({ state, children }: { state: { data?: T; error?: ApiError; reload: () => void }; children: (d: T) => ReactNode }) {
  const { data, error, reload } = state
  return (
    <>
      {error && (
        <div className="notice bad" role="alert"><AlertTriangle size={18} /><span>{error.message}{data ? ' 아래는 마지막으로 읽은 내용입니다.' : ''}</span>
          <button className="btn small" onClick={reload}><RefreshCw size={15} />다시 시도</button></div>
      )}
      {data ? children(data) : !error && <div className="skeleton" role="status">불러오는 중</div>}
    </>
  )
}

const narrow = window.matchMedia('(max-width: 1100px)')
export const useNarrow = () => useSyncExternalStore((f) => { narrow.addEventListener('change', f); return () => narrow.removeEventListener('change', f) }, () => narrow.matches)

// --- 알림 ---

const Toast = createContext<(m: string) => void>(() => {})
export const useToast = () => useContext(Toast)
export function ToastProvider({ children }: { children: ReactNode }) {
  const [msg, set] = useState<{ text: string } | null>(null)
  useEffect(() => {
    if (!msg) return
    const t = setTimeout(() => set(null), 4000)
    return () => clearTimeout(t)
  }, [msg])
  return <Toast.Provider value={(text) => set({ text })}>{children}<div className="toast" role="status" aria-live="polite">{msg && <p>{msg.text}</p>}</div></Toast.Provider>
}

/** 한 번 누르면 끝날 때까지 다시 누를 수 없다. */
export function Act({ run, done, children, className = 'btn', disabled, label }: { run: () => Promise<unknown>; done?: string; children: ReactNode; className?: string; disabled?: boolean; label?: string }) {
  const toast = useToast()
  const [busy, setBusy] = useState(false)
  return (
    <button className={className} disabled={disabled || busy} aria-busy={busy} aria-label={label} onClick={async () => {
      setBusy(true)
      try {
        await run()
        if (done) toast(done)
      } catch (e) {
        toast((e as Error).message)
      } finally {
        setBusy(false)
      }
    }}>{children}</button>
  )
}

// --- 대화상자 ---

export function Dialog({ title, onClose, children, wide }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null)
  const id = useId()
  useLayoutEffect(() => {
    const el = ref.current!
    const from = document.activeElement as HTMLElement | null
    if (!el.open) el.showModal()
    return () => {
      el.close()
      // React가 창을 먼저 떼어 내면 브라우저가 포커스를 돌려주지 못한다. 열었던 버튼이 사라졌으면 본문으로 보낸다.
      setTimeout(() => {
        if (document.querySelector('dialog[open]')) return
        const to = from?.isConnected && from !== document.body ? from : document.getElementById('main')
        to?.focus()
      })
    }
  }, [])
  return (
    <dialog ref={ref} aria-labelledby={id} className={wide ? 'wide' : ''} onCancel={(e) => { e.preventDefault(); onClose() }}>
      <header><h2 id={id}>{title}</h2><button type="button" className="icon" aria-label="닫기" onClick={onClose}><X size={20} /></button></header>
      {children}
    </dialog>
  )
}

export interface FieldDef {
  name: string; label: string; type?: 'text' | 'textarea' | 'number' | 'select' | 'date' | 'month' | 'datetime-local' | 'check' | 'url'
  options?: Record<string, string> | [string, string][]; required?: boolean; hint?: string; value?: string | number | boolean | null; min?: number; step?: string; full?: boolean
}
export function Field({ f }: { f: FieldDef }) {
  const id = useId()
  const p = { id, name: f.name, required: f.required, 'aria-describedby': f.hint ? `${id}h` : undefined }
  const v = f.value == null ? '' : String(f.value)
  if (f.type === 'check') return <label className="check"><input type="checkbox" name={f.name} defaultChecked={!!f.value} />{f.label}</label>
  return (
    <div className={`field ${f.full || f.type === 'textarea' ? 'full' : ''}`}>
      <label htmlFor={id}>{f.label}{!f.required && f.type !== 'select' && <small> 선택</small>}</label>
      {f.type === 'textarea' ? <textarea {...p} rows={3} defaultValue={v} /> : f.type === 'select' ? (
        <select {...p} defaultValue={v}>{(Array.isArray(f.options) ? f.options : Object.entries(f.options ?? {})).map(([k, n]) => <option key={k} value={k}>{n}</option>)}</select>
      ) : <input {...p} type={f.type ?? 'text'} defaultValue={v} min={f.min ?? (f.type === 'number' ? 0 : undefined)} step={f.type === 'number' ? (f.step ?? 'any') : undefined} inputMode={f.type === 'number' ? 'decimal' : undefined} />}
      {f.hint && <small id={`${id}h`}>{f.hint}</small>}
    </div>
  )
}
export type Values = Record<string, string | number | boolean | null>
export function read(form: HTMLFormElement, fields: FieldDef[]): Values {
  const d = new FormData(form)
  return Object.fromEntries(fields.map((f) => {
    const v = String(d.get(f.name) ?? '')
    return [f.name, f.type === 'check' ? d.has(f.name) : f.type === 'number' ? (v === '' ? null : Number(v)) : ['date', 'month', 'datetime-local'].includes(f.type ?? '') || (f.type === 'select' && !v) ? v || null : v]
  }))
}

/** 저장에 실패하면 입력을 지우지 않고 이유를 폼 안에 보여준다. */
export function Form({ fields, onSubmit, submit = '저장', children, extra }: { fields: FieldDef[]; onSubmit: (v: Values) => Promise<unknown>; submit?: string; children?: ReactNode; extra?: ReactNode }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const go = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      await onSubmit(read(e.currentTarget, fields))
    } catch (x) {
      setError((x as Error).message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <form onSubmit={go} className="form">
      {children}
      <div className="fields">{fields.map((f) => <Field key={f.name} f={f} />)}</div>
      {error && <p className="notice bad" role="alert"><AlertTriangle size={18} />{error}</p>}
      <footer>{extra}<button className="btn primary" disabled={busy}>{busy ? '저장 중' : submit}</button></footer>
    </form>
  )
}

/** 버튼 하나로 여는 입력 창 */
export function FormButton({ label, title, fields, submit, onSubmit, done = '저장했습니다.', className = 'btn', children, disabled }: {
  label: ReactNode; title: string; fields: FieldDef[] | (() => FieldDef[]); submit?: string; onSubmit: (v: Values) => Promise<unknown>; done?: string; className?: string; children?: ReactNode; disabled?: boolean
}) {
  const [open, set] = useState<FieldDef[] | null>(null)
  const toast = useToast()
  return (
    <>
      <button type="button" className={className} disabled={disabled} onClick={() => set(typeof fields === 'function' ? fields() : fields)}>{label}</button>
      {open && <Dialog title={title} onClose={() => set(null)}>
        <Form fields={open} submit={submit} onSubmit={async (v) => { await onSubmit(v); set(null); toast(done) }}>{children}</Form>
      </Dialog>}
    </>
  )
}
export const post = (path: string, extra: object = {}) => (v: Values) => send('POST', path, { ...v, ...extra })
export const patch = (path: string) => (v: Values) => send('PATCH', path, v)

export const Segmented = ({ label, value, options, onChange }: { label: string; value: string; options: [string, string][]; onChange: (v: string) => void }) => (
  <div className="segmented" role="group" aria-label={label}>{options.map(([k, n]) => <button key={k} aria-pressed={k === value} onClick={() => onChange(k)}>{n}</button>)}</div>
)
export const Bar = ({ value, max, label, tone = '' }: { value: number; max: number; label: string; tone?: string }) => (
  <div className={`bar ${tone}`} role="img" aria-label={label}><i style={{ width: `${max ? Math.min(100, (value / max) * 100) : 0}%` }} /></div>
)
