import { AlertTriangle, ChevronLeft, ChevronRight, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { send, useApi } from '../api'
import { addDays, BLOCK, day, DOW, hrs, minutes, ymd } from '../format'
import type { Block, Day, Task } from '../types'
import { Dialog, Empty, Form, Loaded, Panel, useToast } from '../ui'

type T = Task & { project_id: number; project_title: string }
interface Data { monday: string; days: (Day & { logged: number; tasks: T[]; due: { run_id: number; project_id: number; project_title: string }[] })[]; available: number; left: number; planned: number; unestimated: number; overdue: T[]; overload: boolean; blocks: Block[] }

export default function Calendar() {
  const [q, setQ] = useSearchParams()
  const today = ymd()
  const week = q.get('week') ?? today
  const state = useApi<Data>(`/calendar?week=${week}`)
  const [edit, setEdit] = useState<Block[] | null>(null)
  const go = (d: string) => setQ({ week: d })
  return (
    <>
      <div className="head"><h1>일정</h1>
        <div className="row"><button className="icon" aria-label="지난주" onClick={() => go(addDays(week, -7))}><ChevronLeft /></button><button className="btn small" onClick={() => setQ({})}>이번 주</button><button className="icon" aria-label="다음 주" onClick={() => go(addDays(week, 7))}><ChevronRight /></button></div>
        <button className="btn" disabled={!state.data} onClick={() => setEdit(state.data!.blocks)}>시간표 고치기</button></div>
      <Loaded state={state}>{(d) => (
        <>
          <Panel><dl className="facts"><div><dt>{day(d.monday)}부터 7일 가용</dt><dd>{hrs(d.available)}</dd></div><div><dt>지금부터 남은 가용</dt><dd>{hrs(d.left)}</dd></div><div><dt>이번 주까지 할 작업의 예상</dt><dd>{hrs(d.planned)}{d.unestimated > 0 && <small>예상 시간 없는 작업 {d.unestimated}개</small>}</dd></div><div><dt>실제 직접 작업</dt><dd>{hrs(d.days.reduce((a, x) => a + x.logged, 0))}</dd></div></dl>
            {d.overload && <p className="notice warn"><AlertTriangle size={18} /><span>할 작업이 남은 가용시간보다 {hrs(d.planned - d.left)} 많습니다.</span></p>}
            {d.overdue.length > 0 && <div className="tight"><h3>기한이 지난 작업</h3>{d.overdue.map((t) => <Link key={t.id} to={`/projects/${t.project_id}?run=${t.run_id}&tab=plan`}>{t.title} <small>{t.project_title}, {day(t.due_date)}</small></Link>)}</div>}</Panel>
          <div className="week">{d.days.map((x, i) => (
            <section key={x.date} className={x.date === today ? 'today' : ''} aria-current={x.date === today ? 'date' : undefined}><h2>{DOW[i]} {Number(x.date.slice(8))}{x.date === today && <small> 오늘</small>}</h2>
              <small>가용 {hrs(x.hours)}{x.logged > 0 && `, 작업 ${hrs(x.logged)}`}</small>
              {x.free.map(([a, b]) => <span key={a} className="num" style={{ color: '#bef264', fontSize: 14 }}>{minutes(a)}~{minutes(b)}</span>)}
              {x.due.map((r) => <Link key={`d${r.run_id}`} className="due" to={`/projects/${r.project_id}?run=${r.run_id}`}><b>마감</b>{r.project_title}</Link>)}
              {x.tasks.map((t) => <Link key={t.id} to={`/projects/${t.project_id}?run=${t.run_id}&tab=plan`}><b>{t.title}</b><small>{t.project_title}{t.est_hours != null && `, ${hrs(t.est_hours)}`}</small></Link>)}</section>))}</div>
          {!d.blocks.length && <Empty action={<button className="btn primary" onClick={() => setEdit([])}>시간표 만들기</button>}>본업, 수면, 운동과 작업 가능한 시간을 넣으면 실제로 쓸 수 있는 시간만 계산합니다.</Empty>}
        </>)}</Loaded>
      {edit && <Editor blocks={edit} onClose={() => setEdit(null)} />}
    </>
  )
}

const hm = (s: string) => (s === '24:00' ? 1440 : Number(s.slice(0, 2)) * 60 + Number(s.slice(3)))
function Editor({ blocks, onClose }: { blocks: Block[]; onClose: () => void }) {
  const [rows, set] = useState(() => [...blocks].sort((a, b) => (a.dow ?? 9) - (b.dow ?? 9) || a.start_min - b.start_min))
  const [days, setDays] = useState<number[]>([0, 1, 2, 3, 4])
  const [kind, setKind] = useState<Block['kind']>('available')
  const [from, setFrom] = useState('19:00')
  const [until, setUntil] = useState('23:00')
  const [date, setDate] = useState('')
  const toast = useToast()
  const add = () => {
    const a = hm(from)
    const b = hm(until)
    if (a === b || (!date && !days.length)) return toast('요일과 시간을 확인하세요.')
    // 자정을 넘기는 수면은 두 날로 나눈다.
    const parts: [number, number, number][] = a < b ? [[0, a, b]] : [[0, a, 1440], ...(b ? [[1, 0, b]] as [number, number, number][] : [])]
    set([...rows, ...parts.flatMap(([n, s, e]): Block[] => date ? [{ dow: null, on_date: addDays(date, n), start_min: s, end_min: e, kind }] : days.map((d) => ({ dow: (d + n) % 7, on_date: null, start_min: s, end_min: e, kind })))])
  }
  return (
    <Dialog title="시간표" wide onClose={onClose}>
      <Form fields={[]} submit="시간표 저장" onSubmit={async () => { await send('PUT', '/availability', { blocks: rows.map(({ dow, on_date, start_min, end_min, kind }) => ({ dow, on_date, start_min, end_min, kind })) }); onClose(); toast('시간표를 저장했습니다.') }}>
        <p className="sub">작업 가능 시간에서 본업, 수면, 운동, 개인 일정과 겹치는 부분을 뺍니다.</p>
        <fieldset className="panel" style={{ margin: 0 }}><legend className="sub">추가할 시간</legend>
          <div className="fields"><div className="field"><label htmlFor="bk">종류</label><select id="bk" value={kind} onChange={(e) => setKind(e.target.value as Block['kind'])}>{Object.entries(BLOCK).map(([k, n]) => <option key={k} value={k}>{n}</option>)}</select></div>
            <div className="field"><label htmlFor="bd">하루만 적용 <small>선택</small></label><input id="bd" type="date" value={date} onChange={(e) => setDate(e.target.value)} /></div>
            <div className="field"><label htmlFor="bf">시작</label><input id="bf" type="time" value={from} onChange={(e) => setFrom(e.target.value)} /></div><div className="field"><label htmlFor="bu">종료</label><input id="bu" type="time" value={until} onChange={(e) => setUntil(e.target.value)} /></div></div>
          {!date && <div className="row" role="group" aria-label="요일">{DOW.map((n, i) => <button key={n} type="button" className="btn small" aria-pressed={days.includes(i)} style={days.includes(i) ? { borderColor: 'var(--accent)', color: 'var(--accent)' } : undefined} onClick={() => setDays(days.includes(i) ? days.filter((x) => x !== i) : [...days, i])}>{n}</button>)}</div>}
          <button type="button" className="btn" onClick={add}>목록에 추가</button></fieldset>
        <ul className="tight">{rows.map((b, i) => <li key={i} className="row"><span style={{ width: 84 }}>{b.on_date ? day(b.on_date) : `매주 ${DOW[b.dow!]}`}</span><span className="num">{minutes(b.start_min)}~{minutes(b.end_min)}</span><span className={b.kind === 'available' ? '' : 'sub'}>{BLOCK[b.kind]}</span><button type="button" className="icon" style={{ marginLeft: 'auto' }} aria-label={`${b.on_date ?? DOW[b.dow!]} ${minutes(b.start_min)} ${BLOCK[b.kind]} 삭제`} onClick={() => set(rows.filter((_, j) => j !== i))}><Trash2 size={17} /></button></li>)}</ul>
      </Form>
    </Dialog>
  )
}
