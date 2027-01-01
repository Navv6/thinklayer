import { useState } from 'react'
import { send, useApi } from '../api'
import { day, dayTime, ENGINE_STATUS, TASK, ymd } from '../format'
import type { Detail, Task } from '../types'
import { Chip, Empty, FormButton, Loaded, Panel } from '../ui'
import { LinkEngine } from './Activity'
import './project-report.css'

type Ticket = { number: number; title: string; state: string; url: string }
type Report = {
  project: { name: string; key: string; repo: string | null }
  roadmap: null | { total: number; done: number; blocked: number; next: number[]
    tasks: (Task & { waiting: boolean; overdue: boolean })[]
    requirements: { id: number; title: string; acceptance: string; scope: string }[] }
  confirmed: { key: string; kind: string; title: string; revision: number }[]
  daily: { date: string; more_runs: boolean; events: { kind: string; outcome: string | null; n: number }[]
    runs: { id: number; actor: string; status: string; goal: string; summary: string; next_step: string }[] }
  open_failures: { id: number; title: string }[]
  github: { status: string; repo?: string; branch?: string; url?: string; fetched_at?: string
    errors?: Record<string, string>; commits?: { sha: string; title: string; url: string; at: string }[]
    pulls?: Ticket[]; issues?: Ticket[]; workflows?: { name: string; sha: string; state: string; url: string }[] }
  fingerprint: string
}

export default function ProjectReport({ d }: { d: Detail }) {
  const [date, setDate] = useState(ymd())
  const path = '/projects/' + d.run.project_id + '/project-mcp'
  const state = useApi<Report>(d.run.engine_key ? path + '?run=' + d.run.id + '&date=' + date : null)
  if (!d.run.engine_key) return <Panel title="Project MCP" aside={<LinkEngine d={d} />}>
    <Empty>ThinkLayer 프로젝트를 연결하면 실행 기록과 GitHub 현황을 함께 볼 수 있습니다.</Empty>
  </Panel>
  return <Loaded state={state}>{r => {
    const g = r.github
    const plan = r.roadmap
    const checks = r.daily.events.filter(e => e.kind === 'verification')
    const local = ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname)
    return <div className="stack project-report">
      <Panel title={r.project.name + ' · ' + r.project.key} aside={<button className="btn small" onClick={state.reload}>다시 조회</button>}>
        <div className="row">
          <LinkEngine d={d} />
          {local && <FormButton label="저장소와 공유 설정" title="Project MCP 연결" className="btn small"
            fields={[
              { name: 'repo', label: '공개 GitHub 저장소', value: r.project.repo, full: true, hint: '소유자/저장소 · 비우면 저장소 연결을 해제합니다.' },
              { name: 'share_plan', label: '이 프로젝트의 계획을 MCP에 공유', type: 'check', value: !!plan, full: true },
            ]} onSubmit={v => send('PATCH', path, { ...v, project: r.project.key })}>
            <p>같은 작업 공간의 에이전트가 모든 실행의 목표·작업·일정·우선순위·막힌 이유·요구사항과 인수 기준을 읽을 수 있습니다. 비용과 대화는 제외합니다.</p>
          </FormButton>}
          <Chip tone={plan ? 'ok' : 'mute'}>{plan ? '계획 공유 중' : '계획 비공개'}</Chip>
        </div>
        <small>결과 대조용 지문 · {r.fingerprint}</small>
      </Panel>
      <div className="cols2">
        <div className="stack c8">
          <Panel title="실행 로드맵" aside={plan && <Chip tone="info">완료 {plan.done}/{plan.total} · 막힘 {plan.blocked}</Chip>}>
            {!plan ? <Empty>PC의 저장소와 공유 설정에서 계획 공유를 켜세요.</Empty> :
              <><p className="sub">우선순위와 기한 순입니다. 선행 작업이 끝나야 다음 작업에 포함됩니다.</p>
                <div className="list">{plan.tasks.map(t => <div key={t.id}>
                  <span className="grow"><b>#{t.id} {t.title}</b>
                    <small>우선순위 {{ high: '높음', normal: '보통', low: '낮음' }[t.priority]}
                      {t.due_date && ' · ' + day(t.due_date)}{t.overdue && ' · 기한 경과'}
                      {t.depends_on && ' · 선행 #' + t.depends_on}{t.waiting && ' 대기 중'}</small>
                    {t.blocked_reason && <small>{t.blocked_reason}</small>}
                  </span>
                  <Chip tone={t.status === 'blocked' ? 'warn' : t.status === 'done' ? 'ok' : 'mute'}>{TASK[t.status]}</Chip>
                </div>)}</div>
                {plan.next.length > 0 && <p>진행 가능 · {plan.next.map(n => '#' + n).join(', ')}</p>}
                {plan.requirements.length > 0 && <details><summary>요구사항 {plan.requirements.length}개</summary>
                  {plan.requirements.map(q => <p key={q.id}>{q.scope === 'out' && '[제외] '}{q.title} <small>{q.acceptance}</small></p>)}
                </details>}</>}
          </Panel>
          <Panel title="일일 보고" aside={<input type="date" aria-label="보고 날짜" className="w" value={date} onChange={e => e.target.value && setDate(e.target.value)} />}>
            <p className="sub">서울 기준 해당 날짜에 진행된 ThinkLayer 실행의 현재 결과와 당일 검증 기록입니다.</p>
            <p>검증 통과 {checks.find(e => e.outcome === 'passed')?.n ?? 0}건 · 실패 {checks.find(e => e.outcome === 'failed')?.n ?? 0}건</p>
            {!r.daily.runs.length && <Empty>해당 날짜에 진행한 실행이 없습니다.</Empty>}
            {r.daily.runs.map(x => <details key={x.id}>
              <summary>#{x.id} · {x.actor} · {ENGINE_STATUS[x.status] ?? x.status} · {x.goal}</summary>
              {x.summary && <p>{x.summary}</p>}{x.next_step && <p>다음 · {x.next_step}</p>}
            </details>)}
            {r.daily.more_runs && <small>최근 실행 50건만 표시합니다.</small>}
          </Panel>
        </div>
        <div className="stack c4">
          <Panel title="GitHub 현황">
            {g.status === 'unlinked' && <Empty>설정에서 공개 저장소를 연결하세요.</Empty>}
            {g.url && <p><a href={g.url} target="_blank" rel="noreferrer">{g.repo}</a> · {g.branch}</p>}
            {g.fetched_at && <small>{dayTime(g.fetched_at)} 조회 · 최대 2분간 재사용</small>}
            {Object.entries(g.errors ?? {}).map(([k, v]) => <p key={k} role="alert">{k} · {v}</p>)}
            {g.commits && <><h3>최근 커밋</h3>{g.commits.map(c => <p key={c.sha}><a href={c.url} target="_blank" rel="noreferrer">{c.sha.slice(0, 7)} · {c.title}</a></p>)}</>}
            {(['pulls', 'issues'] as const).map(k => g[k] && <details key={k}><summary>{k === 'pulls' ? '최근 PR' : '최근 열린 이슈'} · {g[k].length}건</summary>
              {g[k].map(t => <p key={t.number}><a href={t.url} target="_blank" rel="noreferrer">#{t.number} {t.title} · {t.state}</a></p>)}</details>)}
            {g.workflows && <details><summary>최근 Actions · {g.workflows.length}건</summary>
              {g.workflows.map(w => <p key={w.url}><a href={w.url} target="_blank" rel="noreferrer">{w.name} · {w.sha.slice(0, 7)} · {w.state}</a></p>)}</details>}
          </Panel>
          <Panel title="ThinkLayer 확정 사항">
            {r.confirmed.map(x => <p key={x.key}>{x.title} <small>v{x.revision}</small></p>)}
            {!r.confirmed.length && <Empty>확정된 결정이나 요구사항이 없습니다.</Empty>}
          </Panel>
          <Panel title="현재 미해결 실패">{r.open_failures.length ? r.open_failures.map(x => <p key={x.id}>#{x.id} {x.title}</p>) : <Empty>미해결 실패가 없습니다.</Empty>}</Panel>
        </div>
      </div>
    </div>
  }}</Loaded>
}
