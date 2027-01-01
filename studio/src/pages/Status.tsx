import { AlertTriangle, Check, CircleHelp, X } from 'lucide-react'
import { Link } from 'react-router'
import { send, useApi } from '../api'
import { AGENT, dayTime } from '../format'
import { Act, Chip, Empty, Loaded, Panel } from '../ui'
import './project-report.css'

interface Problem { area: string; text: string; fix: string }
interface Server { name: string; command: string; expected: string; installed: boolean; last_use: { agent: string; at: string }[]; probe: null | { ok: boolean; at: string; reason?: string; version?: string; tools?: number; ms?: number } }
interface State {
  checked_at: string; problems: Problem[]; servers: Server[]; sources: { id: number; area: string; name: string; kind: string; ok: boolean | null }[]
  database: { ok: false } | { ok: true; ms: number; version: string; bytes: number; backup_at: string | null; applied: number; missing: string[]; newer: string[]; changed: string[] }
  collector: { state: 'ok' | 'starting' | 'failed' | 'stopped'; at: string | null; error: { type: string; at: string } | null; every_seconds: number; days: number
    agents: { agent: string; found: boolean; files: number; unread: number; collected: number; unlinked: number; last_at: string | null }[] }
}
const local = ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname)
const NAME: Record<string, string> = { thinklayer: 'ThinkLayer', project: 'Project', knowledge: 'Knowledge', evaluation: 'Evaluation', data: 'Data', business: 'Business' }
const COLLECT = { ok: '정상', starting: '첫 수집 중', failed: '실패', stopped: '멈춤' }

const Mark = ({ ok, children }: { ok: boolean | null; children: string }) => <Chip tone={ok == null ? 'mute' : ok ? 'ok' : 'bad'} icon={ok == null ? <CircleHelp size={13} /> : ok ? <Check size={13} /> : <X size={13} />}>{children}</Chip>

/** 홈에는 문제가 있을 때만 나온다. */
export function StatusNotice() {
  const { data } = useApi<State>('/status')
  if (!data?.problems.length) return null
  return <div className="notice bad" role="alert"><AlertTriangle size={18} /><span>{data.problems[0].text}{data.problems.length > 1 && ` 외 ${data.problems.length - 1}건`}</span><Link className="btn small" to="/status">상태 보기</Link></div>
}

function ServerRow({ s }: { s: Server }) {
  const p = s.probe
  return <div><span className="grow"><b>{NAME[s.name]}</b>
    <small>{s.last_use.length ? `마지막 사용 ${s.last_use.map((u) => `${AGENT[u.agent] ?? u.agent} ${dayTime(u.at)}`).join(', ')}` : '최근 30일 사용 기록 없음'}</small>
    {p && <small>{p.ok ? `버전 ${p.version || '미확인'}${p.version !== s.expected ? ` · Studio 기준 ${s.expected}` : ''} · 도구 ${p.tools}개 · ${((p.ms ?? 0) / 1000).toFixed(1)}초` : p.reason} · {dayTime(p.at)} 점검</small>}</span>
    {!s.installed ? <Mark ok={null}>설치 안 됨</Mark> : !p ? <Mark ok={null}>점검 전</Mark> : <Mark ok={p.ok && p.version === s.expected}>{!p.ok ? '응답 없음' : p.version === s.expected ? '실행 가능' : '버전 다름'}</Mark>}</div>
}

export default function Status() {
  const state = useApi<State>('/status')
  return <><div className="head"><h1>상태</h1></div>
    <Loaded state={state}>{(d) => { const db = d.database, c = d.collector; return <div className="stack project-report">
      <Panel title={d.problems.length ? `확인할 문제 ${d.problems.length}건` : '문제 없음'} aside={<small>{dayTime(d.checked_at)} 확인</small>}>
        {d.problems.length ? <div className="list">{d.problems.map((p) => <div key={p.text}><AlertTriangle size={18} aria-hidden="true" /><span className="grow"><b>{p.text}</b><small>{p.fix}</small></span></div>)}</div>
          : <p className="sub">DB, 로그 수집, 등록한 자료에 문제가 없습니다. MCP 서버는 점검을 눌러야 확인됩니다.</p>}
      </Panel>
      <div className="cols2">
        <div className="stack c8">
          <Panel title="MCP 서버" aside={local && <Act className="btn small" done="점검을 마쳤습니다." run={() => send('POST', '/status/probe')}>점검</Act>}>
            <p className="sub">Orca가 채팅마다 서버를 새로 켜므로 항상 연결된 상태는 없습니다. 점검은 서버를 잠깐 켜서 DB 조회까지 확인합니다.{!local && ' 점검은 PC에서 합니다.'}</p>
            <div className="list">{d.servers.map((s) => <ServerRow key={s.name} s={s} />)}</div>
          </Panel>
          <Panel title="로그 수집" aside={<Mark ok={c.state === 'ok' ? true : c.state === 'starting' ? null : false}>{COLLECT[c.state]}</Mark>}>
            <p className="sub">{c.at ? `마지막 수집 ${dayTime(c.at)}` : '아직 수집을 마치지 않았습니다'} · {c.every_seconds}초마다 · 최근 {c.days}일 기록{c.error && ` · 마지막 오류 ${c.error.type} ${dayTime(c.error.at)}`}</p>
            {c.agents.length > 0 && <table className="cards"><thead><tr><th>에이전트</th><th className="n">모은 대화</th><th className="n">연결 안 된 대화</th><th className="n">못 읽은 파일</th><th className="n">마지막 활동</th></tr></thead><tbody>{c.agents.map((a) => <tr key={a.agent}>
              <td>{AGENT[a.agent] ?? a.agent}{!a.found && <small>기록 폴더 없음</small>}</td><td className="n" data-l="모은 대화">{a.collected}</td><td className="n" data-l="연결 안 된 대화">{a.unlinked}</td><td className="n" data-l="못 읽은 파일">{a.unread}</td><td className="n" data-l="마지막 활동">{a.last_at ? dayTime(a.last_at) : '없음'}</td></tr>)}</tbody></table>}
            <p className="sub">연결 안 된 대화는 ThinkLayer 실행을 남긴 적 없는 폴더이거나 다른 작업 공간의 대화입니다. 내용은 저장하지 않습니다.</p>
          </Panel>
        </div>
        <div className="stack c4">
          <Panel title="DB" aside={<Mark ok={db.ok}>{db.ok ? '연결됨' : '연결 안 됨'}</Mark>}>
            {db.ok && <dl className="kv"><dt>응답</dt><dd>{db.ms}ms</dd><dt>PostgreSQL</dt><dd>{db.version}</dd><dt>크기</dt><dd>{(db.bytes / 1_000_000).toFixed(1)}MB</dd>
              <dt>업데이트</dt><dd>{db.missing.length ? `${db.missing.length}개 남음` : `${db.applied}개 모두 적용`}</dd><dt>Studio 백업</dt><dd>{db.backup_at ? dayTime(db.backup_at) : '기록 없음'}</dd></dl>}
          </Panel>
          <Panel title="등록한 자료" aside={<Link className="link" to="/mcp">MCP 화면</Link>}>
            {d.sources.length ? <div className="list">{d.sources.map((x) => <div key={x.id}><span className="grow"><b>{x.name}</b><small>{x.area === 'knowledge' ? '문서 폴더' : x.kind.toUpperCase()}</small></span><Mark ok={x.ok}>{x.ok == null ? '자동 확인 안 함' : x.ok ? '있음' : '없음'}</Mark></div>)}</div> : <Empty>등록한 자료가 없습니다.</Empty>}
          </Panel>
        </div>
      </div>
    </div> }}</Loaded></>
}
