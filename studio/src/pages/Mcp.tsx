import { Search } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router'
import { send, useApi } from '../api'
import { AGENT, hrs, STATUS } from '../format'
import { Act, Chip, Empty, FormButton, Loaded, Panel, type FieldDef } from '../ui'
import './project-report.css'

type Area = 'knowledge' | 'data'
interface Source { id: number; area: Area; key: string; name: string; kind: string; origin: string }
interface Shared { id: number; title: string; kind: string; engine_key: string | null; share_plan: boolean; share_evaluation: boolean; share_business: 'off' | 'work' | 'money' }
interface Agent { agent: string; runs: number; status: Record<string, number>; failures: number; unresolved: number; reviewed: number; review_failed: number; median_minutes: number | null }
interface Job { run_id: number; title: string; status: string; simulated: boolean; target_hours: number | null; direct_hours: number; open_changes: number }
interface Hub { sources: Source[]; projects: Shared[]; agents: Agent[]; engagements: Job[] }
interface Found { match: 'all' | 'partial' | 'none'; total: number; unavailable: string[]; results: { type: string; title: string; excerpt: string; project?: string; ref?: string; source?: string; path?: string; line?: number; state?: string | null }[] }
interface Checked {
  tables: { table: string; rows: number }[]; provenance: { origin: string; place: string; sha256: string; as_of: string }
  quality: null | { table: string; rows: number; duplicate_rows: number; issues: string[]; columns: { name: string; empty: number; distinct: number; types: string[]; min?: number; max?: number }[] }
}
interface Quality { label: string; verdict: string; summary: { required: number; passed: number; failed: number; not_run: number }; requirements: { id: number; title: string; state: string; required: boolean }[] }

const TYPE: Record<string, string> = { document: '문서', decision: '결정', failure: '실패', knowledge_gap: '모르는 개념' }
const STATE: Record<string, string> = { passed: '통과', failed: '실패', untested: '시험 없음', incomplete: '결과 없음', insufficient: '근거 부족' }
const SHARE: Record<string, string> = { off: '공유 안 함', work: '금액 빼고 공유', money: '금액까지 공유' }
const local = ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname)

const fields = (area: Area): FieldDef[] => [
  { name: 'name', label: '이름', required: true },
  { name: 'key', label: '키', required: true, hint: '영문 소문자, 숫자, 하이픈. 에이전트가 이 키로 찾습니다.' },
  { name: 'location', label: area === 'knowledge' ? '폴더 경로' : '파일 경로 또는 https 주소', required: true, full: true, hint: area === 'knowledge' ? '이 PC의 전체 경로. .md와 .txt 문서를 읽습니다.' : 'CSV, JSON, SQLite 파일 또는 키가 필요 없는 공개 API' },
  { name: 'origin', label: '출처와 이용 조건', full: true },
]
const Add = ({ area }: { area: Area }) => local && <FormButton className="btn small" label={area === 'knowledge' ? '문서 폴더 등록' : '데이터 등록'} title={area === 'knowledge' ? '문서 폴더 등록' : '데이터 등록'}
  fields={fields(area)} onSubmit={(v) => send('POST', '/mcp/sources', { ...v, area })}><p>같은 작업 공간의 에이전트가 내용을 읽을 수 있습니다. 고객 자료와 비밀번호가 든 자료는 등록하지 마세요.</p></FormButton>
const Remove = ({ s }: { s: Source }) => local && <Act className="btn small" label={`${s.name} 등록 해제`} done="등록을 해제했습니다. 원본은 그대로입니다." run={() => send('DELETE', `/mcp/sources/${s.id}`)}>해제</Act>

function Knowledge({ rows }: { rows: Source[] }) {
  const [q, set] = useState('')
  const state = useApi<Found>(q ? `/mcp/knowledge?q=${encodeURIComponent(q)}` : null)
  return <Panel title="Knowledge · 지식 찾기" aside={<Add area="knowledge" />}>
    <p className="sub">확정한 결정, 실패와 해결, 모르는 개념과 등록한 문서를 함께 찾습니다.</p>
    {rows.length > 0 && <div className="list">{rows.map((s) => <div key={s.id}><span className="grow"><b>{s.name}</b><small>{s.key}{s.origin && ` · ${s.origin}`}</small></span><Remove s={s} /></div>)}</div>}
    <form role="search" className="row" style={{ flexWrap: 'nowrap' }} onSubmit={(e) => { e.preventDefault(); set(String(new FormData(e.currentTarget).get('q')).trim()) }}>
      <input name="q" className="grow" style={{ minWidth: 0 }} aria-label="지식 검색어" placeholder="예: 포트 충돌" /><button className="btn"><Search size={16} />찾기</button></form>
    {q && <Loaded state={state}>{(d) => <>
      <p role="status">{d.match === 'none' ? '찾은 내용이 없습니다.' : `${d.total}건${d.match === 'partial' ? ' · 모든 단어가 맞은 결과가 없어 일부만 맞은 결과입니다.' : ''}`}</p>
      {d.unavailable.length > 0 && <p role="alert">읽지 못함: {d.unavailable.join(', ')}</p>}
      {d.results.map((r) => <details key={`${r.type}-${r.project ?? r.source}-${r.ref ?? `${r.path}:${r.line}`}`}><summary>{TYPE[r.type]} · {r.title}</summary>
        <p style={{ whiteSpace: 'pre-wrap' }}>{r.excerpt}</p><small>{r.path ? `${r.source}/${r.path}:${r.line}` : `${r.project} · ${r.ref}`}</small></details>)}</>}</Loaded>}
  </Panel>
}

function Check({ source }: { source: Source }) {
  const [table, pick] = useState('')
  const state = useApi<Checked>(`/mcp/data/${source.key}${table ? `?table=${encodeURIComponent(table)}` : ''}`)
  return <Loaded state={state}>{(d) => <div className="stack" style={{ gap: 10 }}>
    {d.tables.length > 1 && <select className="w" aria-label="표" value={d.quality?.table} onChange={(e) => pick(e.target.value)}>{d.tables.map((t) => <option key={t.table}>{t.table}</option>)}</select>}
    {d.quality && <><p>{d.quality.rows.toLocaleString()}행 · {d.quality.issues.length ? `확인할 점 ${d.quality.issues.length}개` : '빈 값, 중복, 섞인 형식 없음'}</p>
      {d.quality.issues.map((x) => <p key={x}>{x}</p>)}
      <div className="scroll"><table><thead><tr><th>열</th><th>형식</th><th className="n">빈 값</th><th className="n">고유값</th><th className="n">범위</th></tr></thead><tbody>{d.quality.columns.map((c) => <tr key={c.name}><td>{c.name}</td><td>{c.types.map((t) => ({ number: '숫자', text: '문자' })[t] ?? t).join(', ') || '없음'}</td><td className="n">{c.empty}</td><td className="n">{c.distinct}</td><td className="n">{c.min == null ? '' : `${c.min} ~ ${c.max}`}</td></tr>)}</tbody></table></div></>}
    <small>출처 {d.provenance.origin} · {d.provenance.place} · 지문 {d.provenance.sha256.slice(0, 12)}</small>
  </div>}</Loaded>
}

function Data({ rows }: { rows: Source[] }) {
  const [open, set] = useState<number | null>(null)
  return <Panel title="Data · 데이터" aside={<Add area="data" />}>
    {rows.length ? <div className="list">{rows.map((s) => <div key={s.id} style={{ flexWrap: 'wrap' }}><span className="grow"><b>{s.name}</b><small>{s.key} · {s.kind.toUpperCase()} · 출처 {s.origin || '미확인'}</small></span>
      <button className="btn small" aria-expanded={open === s.id} onClick={() => set(open === s.id ? null : s.id)}>품질 확인</button><Remove s={s} />
      {open === s.id && <div style={{ flexBasis: '100%', minWidth: 0 }}><Check source={s} /></div>}</div>)}</div>
      : <Empty>CSV, JSON, SQLite 파일이나 공개 API를 등록하면 에이전트가 조회하고 품질과 출처를 확인합니다.</Empty>}
  </Panel>
}

function Coverage({ id }: { id: number }) {
  return <Loaded state={useApi<{ quality: Quality | null }>(`/mcp/projects/${id}/quality`)}>{({ quality: q }) => q ? <>
    <p>{q.label} · {STATE[q.verdict]} · 필수 시험 {q.summary.passed}/{q.summary.required} 통과{q.summary.failed > 0 && `, 실패 ${q.summary.failed}`}</p>
    {q.requirements.map((r) => <p key={r.id}>{r.title} <small>{STATE[r.state]}{!r.required && ' · 선택'}</small></p>)}</> : <p>평가할 실행이 없습니다.</p>}</Loaded>
}

function Evaluation({ agents, projects }: { agents: Agent[]; projects: Shared[] }) {
  return <Panel title="Evaluation · 평가">
    <p className="sub">최근 30일 기록입니다. 맡은 작업이 달라 순위로 쓰지 않습니다.</p>
    {agents.length ? <table className="cards"><thead><tr><th>에이전트</th><th className="n">실행</th><th className="n">성공</th><th className="n">미해결 / 실패</th><th className="n">교차 검증</th><th className="n">중간 소요</th></tr></thead><tbody>{agents.map((a) => <tr key={a.agent}>
      <td>{AGENT[a.agent] ?? a.agent}</td><td className="n" data-l="실행">{a.runs}</td><td className="n" data-l="성공">{a.status.succeeded ?? 0}</td><td className="n" data-l="미해결 / 실패">{a.unresolved} / {a.failures}</td>
      <td className="n" data-l="교차 검증">{a.reviewed ? `${a.reviewed - a.review_failed} / ${a.reviewed} 통과` : '없음'}</td><td className="n" data-l="중간 소요">{a.median_minutes == null ? '없음' : `${a.median_minutes}분`}</td></tr>)}</tbody></table> : <Empty>최근 30일에 기록한 실행이 없습니다.</Empty>}
    {projects.map((p) => <details key={p.id}><summary>{p.title} · 요구사항별 시험</summary><Coverage id={p.id} /></details>)}
  </Panel>
}

function Business({ jobs, projects }: { jobs: Job[]; projects: Shared[] }) {
  return <Panel title="Business · 외주">
    {jobs.length ? <div className="list">{jobs.map((j) => <div key={j.run_id}><span className="grow"><b>{j.title}</b><small>{j.simulated && '모의 · '}직접 {hrs(j.direct_hours)}{j.target_hours != null && ` / 목표 ${hrs(j.target_hours)}`}{j.open_changes > 0 && ` · 결정 전 변경 ${j.open_changes}건`}</small></span><Chip>{STATUS[j.status]}</Chip></div>)}</div>
      : <Empty>{projects.length ? '아래에서 공유할 외주를 고르세요.' : '외주를 만들면 여기서 공유할 수 있습니다.'}</Empty>}
  </Panel>
}

function Sharing({ rows }: { rows: Shared[] }) {
  return <Panel title="에이전트에 공유">
    <p className="sub">같은 작업 공간의 에이전트가 해당 프로젝트의 모든 실행을 읽습니다. 고객 대화와 산출물 원문은 넣지 않습니다.{!local && ' 변경은 PC에서 합니다.'}</p>
    {rows.length ? <div className="list">{rows.map((p) => <div key={p.id}><span className="grow"><Link to={`/projects/${p.id}`}>{p.title}</Link>
      <small>{p.kind !== 'internal' ? SHARE[p.share_business] : !p.engine_key ? 'ThinkLayer 연결 전' : `계획 ${p.share_plan ? '공유 중' : '비공개'} · 평가 ${p.share_evaluation ? '공유 중' : '비공개'}`}</small></span>
      {local && p.kind === 'internal' && p.engine_key && <Act className="btn small" label={`${p.title} 평가 공유 ${p.share_evaluation ? '끄기' : '켜기'}`} done="공유 범위를 바꿨습니다." run={() => send('PATCH', `/mcp/projects/${p.id}`, { evaluation: !p.share_evaluation })}>평가 공유 {p.share_evaluation ? '끄기' : '켜기'}</Act>}
      {local && p.kind !== 'internal' && <FormButton className="btn small" label="공유 범위" title={`${p.title} 공유 범위`} fields={[{ name: 'business', label: '외주 정보', type: 'select', options: SHARE, value: p.share_business, full: true }]} onSubmit={(v) => send('PATCH', `/mcp/projects/${p.id}`, v)}><p>범위, 변경 요청, 시간, 납품 이력을 공유합니다. 금액은 계약액, 예산, 비용입니다.</p></FormButton>}
    </div>)}</div> : <Empty>프로젝트가 없습니다.</Empty>}
  </Panel>
}

export default function Mcp() {
  return <><div className="head"><h1>MCP</h1></div>
    <Loaded state={useApi<Hub>('/mcp')}>{(d) => <div className="cols2 project-report">
      <div className="stack c8"><Knowledge rows={d.sources.filter((s) => s.area === 'knowledge')} /><Data rows={d.sources.filter((s) => s.area === 'data')} /><Evaluation agents={d.agents} projects={d.projects.filter((p) => p.share_evaluation)} /></div>
      <div className="stack c4"><Business jobs={d.engagements} projects={d.projects.filter((p) => p.kind !== 'internal')} /><Sharing rows={d.projects} /></div>
    </div>}</Loaded></>
}
