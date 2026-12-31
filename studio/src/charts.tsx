import { useState } from 'react'
import { hrs } from './format'

/** 추세만 보여주는 작은 선. 값은 옆의 큰 숫자가 맡는다. */
export function Spark({ values, color }: { values: number[]; color: string }) {
  const max = Math.max(...values)
  if (values.length < 2 || !max) return null
  const pts = values.map((v, i) => [(i / (values.length - 1)) * 116 + 2, 36 - (v / max) * 30] as const)
  const line = pts.map(([x, y], i) => `${i ? 'L' : 'M'}${x.toFixed(1)} ${y.toFixed(1)}`).join('')
  return (
    <svg className="spark" viewBox="0 0 120 40" aria-hidden="true">
      <path d={`${line}V38H2Z`} fill={color} opacity=".12" />
      <path d={line} fill="none" stroke={color} strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" />
    </svg>
  )
}

const nice = (m: number) => [1, 2, 4, 8, 12, 16, 20, 24, 40, 60, 80, 120, 200, 400].find((n) => n >= m) ?? Math.ceil(m / 100) * 100

/** 직접시간과 에이전트 시간은 더할 수 없는 값이라 쌓지 않고 나란히 놓는다. */
export function HoursChart({ rows }: { rows: { label: string; title: string; direct: number; agent: number }[] }) {
  const [at, set] = useState<number | null>(null)
  const top = nice(Math.max(...rows.flatMap((r) => [r.direct, r.agent]), 1))
  const every = Math.ceil(rows.length / 10)
  const r = at == null ? null : rows[at]
  return (
    <div className="chart">
      <div className="legend"><span><i className="direct" />직접 작업</span><span><i className="agent" />에이전트</span>
        <output>{r && `${r.title}: 직접 ${hrs(r.direct)}, 에이전트 ${hrs(r.agent)}`}</output></div>
      <div className="plot" onMouseLeave={() => set(null)}>
        {[1, 0.5, 0].map((g) => <span key={g} className="grid" style={{ bottom: `${g * 100}%` }}><b>{top * g}h</b></span>)}
        <div className="cols">{rows.map((d, i) => (
          <button key={d.title} type="button" className={at === i ? 'on' : ''} aria-label={`${d.title} 직접 ${hrs(d.direct)}, 에이전트 ${hrs(d.agent)}`} onMouseEnter={() => set(i)} onFocus={() => set(i)} onBlur={() => set(null)} onClick={() => set(i)}>
            <i className="direct" style={{ height: `${(d.direct / top) * 100}%` }} /><i className="agent" style={{ height: `${(d.agent / top) * 100}%` }} />
          </button>
        ))}</div>
      </div>
      <div className="xaxis" aria-hidden="true">{rows.map((d, i) => <span key={d.title}>{i % every === 0 ? d.label : ''}</span>)}</div>
      <details><summary>표로 보기</summary><div className="scroll"><table><thead><tr><th>기간</th><th className="n">직접 작업</th><th className="n">에이전트</th></tr></thead>
        <tbody>{rows.map((d) => <tr key={d.title}><td>{d.title}</td><td className="n">{hrs(d.direct)}</td><td className="n">{hrs(d.agent)}</td></tr>)}</tbody></table></div></details>
    </div>
  )
}
