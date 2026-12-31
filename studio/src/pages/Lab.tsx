import { Link } from 'react-router'
import { useSession } from '../shell'
import { Empty } from '../ui'
import Projects from './Projects'

export default function Lab() {
  const { settings } = useSession()
  return (
    <><div className="head"><h1>모의 외주</h1>{settings.simulation_enabled && <><Link className="btn" to="/benchmarks">실행 비교</Link><Link className="btn primary" to="/lab/new">모의 외주 시작</Link></>}</div>
      {settings.simulation_enabled ? <Projects fixed="simulation" /> : <Empty action={<Link className="btn" to="/settings">설정 열기</Link>}>모의 외주 실험이 꺼져 있습니다.</Empty>}</>
  )
}
