import { Link, useNavigate } from 'react-router'
import { send } from '../api'
import { useSession } from '../shell'
import { Form } from '../ui'

export default function NewProject() {
  const go = useNavigate()
  const { settings } = useSession()
  return (
    <>
      <div className="head"><h1>새 프로젝트</h1>{settings.simulation_enabled && <Link className="btn" to="/lab/new">모의 외주로 시작</Link>}</div>
      <section className="panel" style={{ maxWidth: 680 }}>
        <p className="sub">외주 원문은 프로젝트를 만든 뒤 ‘외주 초안’ 탭에서 등록할 수 있습니다.</p>
        <Form submit="만들기" fields={[
          { name: 'title', label: '이름', required: true, full: true }, { name: 'goal', label: '목표', type: 'textarea', hint: '끝났을 때 무엇이 되어 있어야 하는지' },
          { name: 'target_hours', label: '목표 직접시간', type: 'number', hint: '넘기면 알려줍니다.' }, { name: 'budget_krw', label: '예산(원)', type: 'number', step: '1' },
          { name: 'duration_days', label: '착수 후 마감까지 일수', type: 'number', min: 1, step: '1' },
        ]} onSubmit={async (v) => { const r = await send<{ project_id: number; run_id: number }>('POST', '/projects', v); go(`/projects/${r.project_id}?run=${r.run_id}`) }} />
      </section>
    </>
  )
}
