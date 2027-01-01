import { Link, useSearchParams } from 'react-router'
import { useApi } from '../api'
import { CLOSED, day, FLOW, hrs, STATUS, won } from '../format'
import { useSession } from '../shell'
import type { ProjectRow } from '../types'
import ProjectActions from './ProjectActions'
import { Empty, Loaded, Risk, Segmented, StatusChip } from '../ui'

export default function Projects({ fixed }: { fixed?: string }) {
  const { settings, has_demo } = useSession()
  const [q, setQ] = useSearchParams()
  const show = fixed ?? q.get('show') ?? 'real'
  const view = q.get('view') ?? 'list'
  const word = (q.get('q') ?? '').toLowerCase()
  const state = useApi<ProjectRow[]>(`/projects?show=${show}`)
  const set = (k: string, v: string) => setQ((p) => { if (v) p.set(k, v); else p.delete(k); return p }, { replace: true })
  const filters: [string, string][] = [['real', '전체'], ...(settings.simulation_enabled ? [['internal', '일반'], ['simulation', '모의 외주']] as [string, string][] : []), ...(has_demo ? [['demo', '데모']] as [string, string][] : [])]
  return (
    <>
      {!fixed && <div className="head"><h1>프로젝트</h1></div>}
      <div className="row">
        {!fixed && filters.length > 1 && <Segmented label="종류" value={show} options={filters} onChange={(v) => set('show', v)} />}
        <Segmented label="보기" value={view} options={[['list', '목록'], ['board', '단계별']]} onChange={(v) => set('view', v)} />
        <label className="check" style={{ marginLeft: 'auto' }}><input type="checkbox" checked={q.get('closed') === '1'} onChange={(e) => set('closed', e.target.checked ? '1' : '')} />끝난 실행 포함</label>
        <input className="w" type="search" aria-label="이름으로 거르기" placeholder="이름으로 거르기" value={q.get('q') ?? ''} onChange={(e) => set('q', e.target.value)} />
      </div>
      {show === 'demo' && <p className="sub">예시 프로젝트는 <Link to="/settings">설정의 둘러보기 예시</Link>에서 한꺼번에 지웁니다.</p>}
      <Loaded state={state}>{(all) => {
        const rows = all.filter((r) => (q.get('closed') === '1' || !CLOSED.includes(r.status)) && `${r.project_title} ${r.goal} ${r.label}`.toLowerCase().includes(word))
        if (!rows.length) return <Empty action={<Link className="btn primary" to={fixed ? '/lab/new' : '/projects/new'}>{fixed ? '모의 외주 시작' : '새 프로젝트'}</Link>}>{all.length ? '조건에 맞는 프로젝트가 없습니다. 끝난 실행을 포함하거나 검색어를 바꿔 보세요.' : '아직 프로젝트가 없습니다.'}</Empty>
        return view === 'board' ? <Board rows={rows} /> : (
          <section className="panel"><table className="cards"><thead><tr><th>프로젝트</th><th>상태</th><th>마감</th><th className="n">직접 시간</th><th className="n">작업</th><th className="n">통과한 검증</th><th className="n">시간당</th><th>관리</th></tr></thead><tbody>
            {rows.map((p) => (
              <tr key={p.id}><td><Link to={`/projects/${p.project_id}?run=${p.id}`}>{p.project_title}</Link><br /><small>{p.label}{p.representative && ', 대표 실행'}{p.close_reason && `: ${p.close_reason}`}</small></td>
                <td className="wide"><div className="row"><StatusChip status={p.status} paused={p.paused} /><Risk items={p.risks} />{p.blocked.length > 0 && <Risk items={[`막힘 ${p.blocked.length}`]} />}</div></td>
                <td data-l="마감">{p.due_at ? day(p.due_at) : <span className="mute">없음</span>}</td>
                <td className="n" data-l="직접 시간">{hrs(p.direct_hours)}{p.target_hours && <small> / {hrs(p.target_hours)}</small>}</td>
                <td className="n" data-l="작업">{p.tasks_done} / {p.tasks_total}</td><td className="n" data-l="통과한 검증">{p.checks_passed} / {p.checks_total}</td>
                <td className="n" data-l="시간당">{p.hourly_krw ? won(p.hourly_krw) : <span className="mute">미산정</span>}</td>
                <td className="wide">{!p.is_demo && <ProjectActions id={p.project_id} title={p.project_title} goal={p.goal} />}</td></tr>))}
          </tbody></table></section>)
      }}</Loaded>
    </>
  )
}

function Board({ rows }: { rows: ProjectRow[] }) {
  const keys = [...new Set([...rows.flatMap((r) => FLOW[r.kind]), ...rows.map((r) => r.status)])].filter((s) => rows.some((r) => r.status === s))
  return <div className="board" tabIndex={0} aria-label="단계별 보기">{keys.map((s) => {
    const at = rows.filter((r) => r.status === s)
    return <section key={s}><h2>{STATUS[s]} {at.length}</h2>{at.map((p) => (
      <Link key={p.id} className="panel" to={`/projects/${p.project_id}?run=${p.id}`}><b>{p.project_title}</b><small>{p.label}, 직접 {hrs(p.direct_hours)}</small>{(p.paused || p.risks.length > 0 || p.blocked.length > 0) && <div className="row">{p.paused && <StatusChip status={p.status} paused />}<Risk items={[...p.risks, ...(p.blocked.length ? [`막힘 ${p.blocked.length}`] : [])]} /></div>}</Link>))}</section>
  })}</div>
}
