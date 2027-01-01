import { useState } from 'react'
import { dayTime } from '../format'
import type { Detail, ScreenChange } from '../types'
import { Empty, Panel, Segmented } from '../ui'

const src = (id: number) => `/api/screens/${id}`

/** 에이전트가 남긴 화면 변경을 전후로 비교한다. */
export function ScreensTab({ d }: { d: Detail }) {
  if (!d.run.engine_key) return <Panel><Empty>개발 탭에서 ThinkLayer 프로젝트를 연결하면 에이전트가 바꾼 화면을 비교할 수 있습니다.</Empty></Panel>
  if (!d.screens.length) return <Panel><Empty>화면 기록이 없습니다. 에이전트가 화면을 바꾸고 ui_change로 기록하면 여기에 나옵니다.</Empty></Panel>
  return <div className="stack">{d.screens.map((s) => <Change key={s.id} s={s} />)}</div>
}

function Change({ s }: { s: ScreenChange }) {
  const [view, setView] = useState('side')
  const [ratio, setRatio] = useState(50)
  const both = s.before != null && s.after != null
  const shot = (id: number | null, name: string, none: string) => (
    <figure><figcaption>{name}</figcaption>{id == null ? <p className="none">{none}</p> : <a href={src(id)} target="_blank" rel="noreferrer"><img src={src(id)} alt={`${s.screen} ${name}`} loading="lazy" /></a>}</figure>
  )
  return (
    <Panel title={s.title} aside={both && <Segmented label={`${s.title} 보기 방식`} value={view} options={[['side', '나란히'], ['over', '겹쳐 보기']]} onChange={setView} />}>
      <p className="sub">{s.screen}{s.size && ` · ${s.size}`} · {s.actor} · {dayTime(s.created_at)}</p>
      {s.detail && <p className="pre">{s.detail}</p>}
      {both && view === 'over' ? (
        <div className="overlay">
          <div><img src={src(s.before!)} alt={`${s.screen} 바꾸기 전`} /><img src={src(s.after!)} alt={`${s.screen} 바꾼 뒤`} style={{ clipPath: `inset(0 0 0 ${100 - ratio}%)` }} /></div>
          <label>바꾼 뒤 화면 {ratio}%<input type="range" min={0} max={100} value={ratio} onChange={(e) => setRatio(Number(e.target.value))} /></label>
        </div>
      ) : <div className="shots">{shot(s.before, '바꾸기 전', '이전 화면이 없습니다.')}{shot(s.after, '바꾼 뒤', '화면 파일을 찾지 못했습니다.')}</div>}
    </Panel>
  )
}
