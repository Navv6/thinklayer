import { Download } from 'lucide-react'
import { useRef, useState } from 'react'
import { Link } from 'react-router'
import { api, send } from '../api'
import { dayTime, won } from '../format'
import { useSession } from '../shell'
import { Act, Dialog, FormButton, Panel, useToast } from '../ui'

interface Preview { exported_at: string; tables: { name: string; current: number; incoming: number }[]; projects: string[] }
const NAME: Record<string, string> = { projects: '프로젝트', runs: '실행', messages: '대화', requirements: '요구사항', changes: '변경 요청', tasks: '작업', time_entries: '시간 기록', costs: '비용', tests: '검증 항목', artifacts: '산출물' }

function Phone({ url }: { url: string }) {
  const [code, setCode] = useState('')
  const make = async () => {
    const r = await api<{ code: string; seconds: number }>('POST', '/phone/code')
    setCode(`${r.code.slice(0, 4)} ${r.code.slice(4)}`)
  }
  return (
    <Panel title="휴대폰 연결" aside={<Act className="btn small primary" done="5분 안에 휴대폰에 넣으세요." run={make}>번호 만들기</Act>}>
      <p className="sub">휴대폰에서 Tailscale을 켜고 아래 주소를 연 뒤 번호를 넣습니다. 번호는 5분 동안 한 번만 쓸 수 있습니다. 한 번 연결하면 Studio를 다시 켜도 기억하고, 30일 동안 쓰지 않으면 끊깁니다. 휴대폰을 잃어버리면 모두 끊으세요.</p>
      <dl className="kv"><dt>주소</dt><dd>{url.replace('https://', '')}</dd>{code && <><dt>연결 번호</dt><dd><strong className="num" style={{ fontSize: 28 }}>{code}</strong></dd></>}</dl>
      <div className="row"><Act className="btn small" done="연결한 휴대폰을 모두 끊었습니다." run={async () => { await api('POST', '/phone/reset'); setCode('') }}>모든 휴대폰 끊기</Act></div></Panel>
  )
}

export default function Settings() {
  const { settings: s, has_demo, phone_url } = useSession()
  const file = useRef<HTMLInputElement>(null)
  const toast = useToast()
  const [plan, setPlan] = useState<{ doc: unknown; p: Preview } | null>(null)
  return (
    <>
      <div className="head"><h1>설정</h1></div>
      <div className="stack" style={{ maxWidth: 760 }}>
        <Panel title="모의 외주 실험" aside={<Act className={s.simulation_enabled ? 'btn' : 'btn primary'} done={s.simulation_enabled ? '껐습니다. 진행 중이던 모의 외주는 멈췄습니다.' : '켰습니다.'} run={() => send('PATCH', '/settings', { simulation_enabled: !s.simulation_enabled })}>{s.simulation_enabled ? '끄기' : '켜기'}</Act>}>
          <p className="sub">가상 고객과 의뢰부터 인수까지 진행하며 시간과 비용을 잽니다. 끄면 새로 만들거나 진행할 수 없고 기록은 읽을 수 있습니다. 일반 프로젝트에는 영향이 없습니다.</p>
          {s.simulation_enabled && <div className="row"><Link className="btn small" to="/lab">모의 외주 보기</Link></div>}</Panel>
        <Panel title="목표와 예산" aside={<FormButton className="btn small" label="고치기" title="목표와 예산" fields={[{ name: 'monthly_target_krw', label: '월 매출 목표(원)', type: 'number', step: '1', value: s.monthly_target_krw, full: true, hint: '이 컴퓨터의 데이터베이스에만 저장합니다.' }, { name: 'budget_krw', label: '월 비용 예산(원)', type: 'number', step: '1', value: s.budget_krw, full: true }]} onSubmit={(v) => send('PATCH', '/settings', v)} />}>
          <dl className="kv"><dt>월 매출 목표</dt><dd>{s.monthly_target_krw == null ? '입력 전' : won(s.monthly_target_krw)}</dd><dt>월 비용 예산</dt><dd>{s.budget_krw == null ? '입력 전' : won(s.budget_krw)}</dd></dl></Panel>
        {phone_url && <Phone url={phone_url} />}
        <Panel title="주간 시간표" aside={<Link className="btn small" to="/calendar">일정에서 고치기</Link>}><p className="sub">본업과 개인 일정은 일정 화면에서 넣습니다. 본업 시간은 개입이 본업과 겹쳤는지 계산할 때도 씁니다.</p></Panel>
        <Panel title="둘러보기 예시" aside={has_demo ? <Act className="btn small" done="예시를 지웠습니다." run={() => send('DELETE', '/demo')}>지우기</Act> : <Act className="btn small" done="예시를 넣었습니다. 홈에서 '데모'를 고르세요." run={() => send('POST', '/demo')}>넣기</Act>}><p className="sub">만들어 낸 기록입니다. 데모 필터에서만 보이고 실제 통계에 더하지 않습니다.</p></Panel>
        <Panel title="백업과 복원"><p className="sub">모든 기록을 JSON 파일로 내려받습니다. 파일에 고객 대화와 금액이 들어 있으니 공개된 곳에 두지 마세요. 가상 고객의 비공개 조건은 넣지 않습니다.</p>
          <div className="row"><a className="btn" href="/api/backup"><Download size={17} />백업 받기</a><button className="btn" onClick={() => file.current?.click()}>백업에서 복원</button>
            <input ref={file} type="file" accept=".json,application/json" hidden aria-label="백업 파일" onChange={async (e) => {
              const f = e.target.files?.[0]
              e.target.value = ''
              if (!f) return
              try {
                const doc = JSON.parse(await f.text())
                setPlan({ doc, p: await api<Preview>('POST', '/restore/preview', doc) })
              } catch (x) {
                toast(x instanceof SyntaxError ? 'JSON 파일이 아닙니다.' : (x as Error).message)
              }
            }} /></div></Panel>
      </div>
      {plan && <Dialog title="이 백업으로 바꿀까요?" onClose={() => setPlan(null)}><div className="stack"><p>{dayTime(plan.p.exported_at)}에 만든 백업입니다. 지금 기록은 모두 지워지고 백업 내용으로 바뀝니다.</p>
        <table><thead><tr><th>기록</th><th className="n">지금</th><th className="n">복원 후</th></tr></thead><tbody>{plan.p.tables.filter((t) => NAME[t.name]).map((t) => <tr key={t.name}><td>{NAME[t.name]}</td><td className="n">{t.current}</td><td className="n">{t.incoming}</td></tr>)}</tbody></table>
        <div className="row" style={{ justifyContent: 'flex-end' }}><a className="btn" href="/api/backup">지금 기록 먼저 백업</a><Act className="btn danger" done="복원했습니다." run={async () => { await send('POST', '/restore', plan.doc); setPlan(null) }}>지금 기록을 지우고 복원</Act></div></div></Dialog>}
    </>
  )
}
