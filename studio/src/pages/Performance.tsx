import { Link } from 'react-router'
import { day, STATUS } from '../format'
import type { Status } from '../types'
import { Empty, Panel } from '../ui'
import './performance.css'

type Score = {
  planned: number; assessed: number; tasks: number; evaluated: number; matches: number; unknown: number
  compared: number; agreed: number; rework: number; clean: number; touches: number; minutes: number; passed: number
}
export type ProjectStats = {
  project_id: number; title: string; ended: number; active: number; totals: Score
  history: (Score & { id: number; label: string; ended_at: string; status: Status; ai_status: string })[]
}

function ratio(n: number, d: number) {
  return d ? Math.round(1000 * n / d) / 10 + '% (' + n + '/' + d + ')' : '표본 없음'
}

export function Performance({ projects }: { projects: ProjectStats[] }) {
  return <Panel title="프로젝트별 무인 작업 성과" aside={<small>전체 기간</small>} className="performance">
    <p className="sub">월 선택과 관계없이 최초 계획을 저장한 종료 실행을 집계합니다. 중단된 실행도 포함합니다.</p>
    {!projects.length && <Empty>프로젝트의 계획 탭에서 최초 계획을 저장하고 자동 검토를 켜세요.</Empty>}
    {projects.map(p => {
      const t = p.totals
      return <details key={p.project_id}>
        <summary>
          <b>{p.title}</b>
          <span>종료 {p.ended} · 진행 {p.active}</span>
          <span>계획 {p.history.length} · AI 검토 {t.assessed ?? 0}</span>
          <strong>{p.history.length ? '무개입 후보 ' + ratio(t.clean, t.planned) : '집계 대기'}</strong>
        </summary>
        {!p.history.length ? <p>최초 계획을 저장한 종료 실행이 없습니다.</p> : <>
          <dl>
            <div><dt>AI 계획 충족률</dt><dd>{ratio(t.matches, t.evaluated)}</dd><small>판단 보류 {t.unknown} · 미평가 {t.tasks - t.evaluated}</small></div>
            <div><dt>AI와 사람 판정 일치율</dt><dd>{ratio(t.agreed, t.compared)}</dd><small>양쪽 모두 판정한 작업</small></div>
            <div><dt>사람 개입 기록</dt><dd>{t.touches}회 · {t.minutes}분</dd><small>실행당 평균 {(t.minutes / t.planned).toFixed(1)}분</small></div>
            <div><dt>재작업 실행 비율</dt><dd>{ratio(t.rework, t.planned)}</dd><small>반려 또는 재작업 시간 기록</small></div>
          </dl>
          <p className="sub">완료 및 필수 시험 통과 {t.passed}/{t.planned}회 · 계획 없이 종료 {p.ended - t.planned}회</p>
          <table className="cards"><thead><tr><th>실행</th><th>AI 일치 작업</th><th>사람과 일치</th><th>개입</th><th>재작업</th><th>무개입 후보</th></tr></thead>
            <tbody>{p.history.map(r => <tr key={r.id}>
              <td><Link to={'/projects/' + p.project_id + '?run=' + r.id + '&tab=plan'}>{r.label}</Link><br /><small>{day(r.ended_at)} · {STATUS[r.status]}</small></td>
              <td data-l="AI 일치 작업">{r.assessed ? r.matches + '/' + r.tasks : r.ai_status === 'error' ? '검토 실패' : '미평가'}</td>
              <td data-l="사람과 일치">{ratio(r.agreed, r.compared)}</td>
              <td data-l="개입">{r.touches}회 · {r.minutes}분</td>
              <td data-l="재작업">{r.rework ? '있음' : '기록 없음'}</td>
              <td data-l="무개입 후보">{r.clean ? '해당' : '제외'}</td>
            </tr>)}</tbody>
          </table>
        </>}
      </details>
    })}
    <p className="sub">무개입 후보는 최초 작업 전부가 AI 일치이고 필수 시험을 모두 통과해 완료된 실행 중, 사람과의 판정 차이·개입·재작업·검토 외 직접시간 기록이 없는 경우입니다. 기록되지 않은 개입은 확인할 수 없습니다.</p>
  </Panel>
}
