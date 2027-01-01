import { Activity, BarChart3, CalendarDays, FlaskConical, Folder, House, Inbox, MoreHorizontal, Play, Plug, Plus, Receipt, Search, Settings as Gear, Square } from 'lucide-react'
import { createContext, useContext, useEffect, useState } from 'react'
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router'
import { api, refresh, send, useApi } from './api'
import { CATEGORY, CLOSED } from './format'
import type { ProjectRow, Session, Timer } from './types'
import { Act, Dialog, Form, Loaded, Panel, useToast, type FieldDef } from './ui'

const Ctx = createContext<Session | null>(null)
export const useSession = () => useContext(Ctx)!

function Elapsed({ since }: { since: string }) {
  const [now, set] = useState(Date.now)
  useEffect(() => {
    const t = setInterval(() => set(Date.now()), 1000)
    return () => clearInterval(t)
  }, [])
  const s = Math.max(0, Math.floor((now - Date.parse(since)) / 1000))
  return <b className="num">{[s / 3600, (s / 60) % 60, s % 60].map((x) => String(Math.floor(x)).padStart(2, '0')).join(':')}</b>
}

export function StartTimer({ runId, className = 'btn', children }: { runId?: number; className?: string; children?: React.ReactNode }) {
  const [fields, set] = useState<FieldDef[] | null>(null)
  const toast = useToast()
  const open = async () => {
    try {
      const rows = runId ? [] : (await api<ProjectRow[]>('GET', '/projects')).filter((r) => !CLOSED.includes(r.status) && !r.paused)
      set([
        ...(runId ? [] : [{ name: 'run_id', label: '프로젝트', type: 'select', options: [...rows.map((r) => [String(r.id), `${r.project_title} · ${r.label}`] as [string, string]), ['', '공통 운영']], value: rows[0] ? String(rows[0].id) : '' } as FieldDef]),
        { name: 'category', label: '하는 일', type: 'select', options: CATEGORY, value: rows.length || runId ? 'build' : 'operations' }, { name: 'note', label: '메모', full: true },
      ])
    } catch (e) {
      toast((e as Error).message)
    }
  }
  return (
    <>
      <button type="button" className={className} onClick={open}>{children ?? <><Play size={16} />시간 기록</>}</button>
      {fields && <Dialog title="시간 기록 시작" onClose={() => set(null)}>
        <Form fields={fields} submit="시작" onSubmit={async (v) => { await send('POST', '/time/start', { ...v, run_id: runId ?? (v.run_id ? Number(v.run_id) : null) }); set(null) }} />
      </Dialog>}
    </>
  )
}
export const RunningTimer = ({ timer }: { timer: Timer }) => (
  <div className="timer" title={`${timer.project_title ?? '공통 운영'} · ${CATEGORY[timer.category]}`}>
    <span className="dot" aria-hidden="true" /><span className="who">{timer.project_title ?? '공통 운영'}</span><Elapsed since={timer.started_at} />
    <Act className="icon" label="타이머 종료" done="시간을 기록했습니다." run={() => send('POST', '/time/stop')}><Square size={15} fill="currentColor" /></Act>
  </div>
)

function Finder() {
  const go = useNavigate()
  const { settings } = useSession()
  const { data } = useApi<ProjectRow[]>('/projects')
  const seen = new Set<number>()
  const rows = (data ?? []).filter((r) => (settings.simulation_enabled || r.kind !== 'simulation') && !seen.has(r.project_id) && seen.add(r.project_id))
  return (
    <form className="finder" role="search" onSubmit={(e) => {
      e.preventDefault()
      const q = String(new FormData(e.currentTarget).get('q')).trim().toLowerCase()
      const hit = rows.filter((r) => r.project_title.toLowerCase().includes(q))
      if (q) go(hit.length === 1 ? `/projects/${hit[0].project_id}` : `/projects?q=${encodeURIComponent(q)}`)
      e.currentTarget.reset()
    }}>
      <Search size={17} aria-hidden="true" /><input name="q" list="all-projects" placeholder="프로젝트 찾기" aria-label="프로젝트 찾기" autoComplete="off" />
      <datalist id="all-projects">{rows.map((r) => <option key={r.project_id} value={r.project_title} />)}</datalist>
    </form>
  )
}

const MENU = [
  { to: '/', icon: House, name: '홈' }, { to: '/projects', icon: Folder, name: '프로젝트' }, { to: '/inbox', icon: Inbox, name: '받은 요청' }, { to: '/calendar', icon: CalendarDays, name: '일정' }, { to: '/analytics', icon: BarChart3, name: '분석' }, { to: '/costs', icon: Receipt, name: '비용' }, { to: '/mcp', icon: Plug, name: 'MCP' }, { to: '/status', icon: Activity, name: '상태' },
]

/** 휴대폰에서 처음 열었을 때 PC에 뜬 번호를 넣는다. 키를 붙인 링크로 여는 이 컴퓨터에는 보이지 않는다. */
const Unlock = ({ done }: { done: () => void }) => (
  <main id="main" tabIndex={-1}><Panel title="휴대폰 연결"><p className="sub">PC의 Studio에서 설정 → 휴대폰 연결 → 번호 만들기를 누르고, 화면에 나온 여덟 자리를 넣으세요.</p>
    <Form fields={[{ name: 'code', label: '연결 번호', required: true, full: true }]} submit="연결" onSubmit={async (v) => { await api('POST', '/phone/open', { code: v.code }); done() }} /></Panel></main>
)
const remote = () => !['127.0.0.1', 'localhost', '[::1]'].includes(location.hostname)

export function Shell() {
  const state = useApi<Session>('/session')
  const { pathname } = useLocation()
  useEffect(() => { window.scrollTo(0, 0) }, [pathname])
  const count = state.data?.inbox_count ?? 0
  const badge = (to: string) => to === '/inbox' && count > 0 && <em aria-label={`${count}건`}>{count}</em>
  return (
    <div className="shell">
      <a className="skip" href="#main">본문으로 이동</a>
      <aside>
        <NavLink to="/" className="brand"><img src="/favicon.svg" alt="" width="30" height="30" />ThinkLayer Studio</NavLink>
        <nav aria-label="주 메뉴">{MENU.map((m) => <NavLink key={m.to} to={m.to} end={m.to === '/'}><m.icon size={20} />{m.name}{badge(m.to)}</NavLink>)}</nav>
        <nav aria-label="설정"><NavLink to="/settings"><Gear size={20} />설정</NavLink></nav>
      </aside>
      <div className="body">
        {state.error?.code === 'LOCKED' && remote() ? <Unlock done={() => { refresh(); state.reload() }} /> : <Loaded state={state}>{(s) => (
          <Ctx.Provider value={s}>
            <div className="topbar"><Finder />{s.timer ? <RunningTimer timer={s.timer} /> : <StartTimer />}<NavLink to="/projects/new" className="btn"><Plus size={18} /><span>새 프로젝트</span></NavLink></div>
            <main id="main" tabIndex={-1}><Outlet /></main>
          </Ctx.Provider>
        )}</Loaded>}
      </div>
      <nav className="bottom" aria-label="주 메뉴">
        {MENU.slice(0, 4).map((m) => <NavLink key={m.to} to={m.to} end={m.to === '/'}><m.icon size={22} />{m.name}{badge(m.to)}</NavLink>)}
        <NavLink to="/more"><MoreHorizontal size={22} />더보기</NavLink>
      </nav>
    </div>
  )
}

export function More() {
  const { settings } = useSession()
  return (
    <><h1>더보기</h1><nav className="panel list" aria-label="더보기">
      <NavLink to="/analytics"><BarChart3 size={20} />분석</NavLink>
      <NavLink to="/costs"><Receipt size={20} />비용</NavLink>
      <NavLink to="/mcp"><Plug size={20} />MCP</NavLink>
      <NavLink to="/status"><Activity size={20} />상태</NavLink>
      {settings.simulation_enabled && <NavLink to="/lab"><FlaskConical size={20} />모의 외주</NavLink>}
      <NavLink to="/settings"><Gear size={20} />설정</NavLink>
    </nav></>
  )
}
