import { useState } from 'react'
import { send, useApi } from '../api'
import type { Detail } from '../types'
import { Act, Loaded, Panel, Segmented } from '../ui'

const phases: [string, string][] = [['bid', '수주 전 제안'], ['delivery', '수주 후 범위 확인']]
const sections = {
  requirements: '요구사항 해석', approach: '제작 방향', scope: '포함·제외 범위', deliverables: '산출물과 검수 기준',
  plan: '실행 계획', questions: '확인 질문', assumptions: '가정과 추정', estimate: '견적 초안 · 미확정',
}
interface DocumentData {
  version: number
  origin?: string
  allow_import?: boolean
  provider?: string
  source?: string
  analysis?: Record<keyof typeof sections, string> & { evidence: string[] }
  draft?: string
  edited?: boolean
}

export default function Drafts({ d }: { d: Detail }) {
  const [phase, setPhase] = useState('bid')
  const [dirty, setDirty] = useState(false)
  const [busy, setBusy] = useState('')
  const path = `/runs/${d.run.id}/drafts/${phase}`
  const state = useApi<DocumentData>(path)
  return <>
    <div className="head">
      <h2>외주 초안</h2>
      <Segmented label="문서 용도" options={phases} value={phase} onChange={(next) => {
        if (next === phase || busy || (dirty && !confirm('저장하지 않은 수정을 버리고 문서를 전환할까요?'))) return
        setDirty(false)
        setPhase(next)
      }} />
    </div>
    <p className="sub">{phase === 'bid' ? '의뢰 내용을 바탕으로 고객에게 제안할 범위와 예상 비용을 정리합니다.' :
      '계약서나 합의 내용을 따로 붙여넣어 범위와 실행 계획을 대조합니다. 수주 전 제안은 가져오지 않습니다.'}
      {' '}문서 선택은 수주·계약 상태나 실제 작업 계획을 변경하지 않습니다.</p>
    <Loaded state={state}>{(data) => <Editor key={path} projectId={d.run.project_id} initial={data} path={path} readonly={!!d.readonly}
      busy={busy} setBusy={setBusy} setDirty={setDirty} />}</Loaded>
  </>
}

function Editor({ projectId, initial, path, readonly, busy, setBusy, setDirty }: {
  projectId: number; initial: DocumentData; path: string; readonly: boolean; busy: string
  setBusy: (value: string) => void; setDirty: (value: boolean) => void
}) {
  const [doc, setDoc] = useState(initial)
  const [source, setSource] = useState(doc.source ?? '')
  const [origin, setOrigin] = useState(doc.origin ?? '')
  const [allow, setAllow] = useState(!!doc.allow_import)
  const [draft, setDraft] = useState(doc.draft ?? '')
  const [checked, setChecked] = useState(false)
  const [error, setError] = useState('')
  const sourceChanged = source !== (doc.source ?? '') || origin !== (doc.origin ?? '') || allow !== !!doc.allow_import
  const draftChanged = draft !== (doc.draft ?? '')
  const locked = readonly || !!busy
  const a = doc.analysis
  async function save(action: 'source' | 'edit') {
    setBusy(action)
    setError('')
    try {
      const fields = action === 'source' ? { source, origin, allow_import: allow } : { draft }
      const saved = await send<DocumentData>('POST', path, { action, version: doc.version, ...fields })
      setDoc(saved)
      setOrigin(saved.origin ?? '')
      setAllow(!!saved.allow_import)
      setSource(saved.source ?? '')
      setDraft(saved.draft ?? '')
      setDirty(false)
      setChecked(false)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy('')
    }
  }
  return <div className="stack">
    <Panel title="1. 원문" aside={<small>{sourceChanged ? '저장하지 않은 변경' : doc.source ? '저장됨' : '미등록'}</small>}>
      <label className="tight">의뢰·합의 원문
        <textarea rows={7} maxLength={20000} value={source} readOnly={locked || !!a}
          placeholder="개인정보와 인증 정보를 제거한 뒤 원문을 붙여넣으세요."
          onChange={(e) => { setSource(e.target.value); setDirty(true); setChecked(false) }} />
      </label>
      <label className="tight">출처 · 공고 주소 또는 문서명
        <input value={origin} maxLength={500} readOnly={locked || !!a}
          onChange={e => { setOrigin(e.target.value); setDirty(true) }} />
      </label>
      {!readonly && !a && <label className="row"><input type="checkbox" checked={allow}
        disabled={locked} onChange={e => { setAllow(e.target.checked); setDirty(true) }} />
        이 원문에 Orca 초안 1회 등록 허용</label>}
      <small>최대 20,000자 · 저장한 내용은 Studio 백업에 포함됩니다. 일부 비밀값은 자동으로 가려집니다.</small>
      {!readonly && !a && <div className="row">
        <button className="btn primary" disabled={locked || !sourceChanged || !source.trim() || (allow && !origin.trim())}
          onClick={() => save('source')}>원문 저장</button>
      </div>}
      {!a && doc.allow_import && !sourceChanged && <div className="notice sim">
        <span>Orca에서 분석 후 submit_studio_draft 호출을 직접 요청하세요. 등록 후 새로고침하세요.</span>
        <code>프로젝트 {projectId} · {path} · v{doc.version}</code>
      </div>}
    </Panel>
    {error && <p className="notice bad" role="alert">{error}</p>}
    {a && <>
      {sourceChanged && <p className="notice warn">아래 분석과 초안은 변경 전 원문 기준입니다.</p>}
      <Panel title="2. 원문 근거 · 직접 인용">
        {a.evidence.map((text, i) => <p className="pre" key={i}>“{text}”</p>)}
      </Panel>
      <Panel title={doc.provider === 'orca' ? '3. Orca 분석과 추정' : '3. 기존 분석과 추정'} aside={<small>원문과 대조 필요</small>}>
        <div className="cols2">{Object.entries(sections).map(([key, label]) =>
          <div className="c6 tight" key={key}><h3>{label}</h3><p className="sub pre">{a[key as keyof typeof sections]}</p></div>)}</div>
      </Panel>
      <Panel title="4. 고객 전달용 문안" aside={<small>{draftChanged ? '수정 중' : doc.edited ? '수정본 저장됨' : '검토 전 초안'}</small>}>
        <textarea aria-label="고객 전달용 문안" rows={16} maxLength={45000} value={draft} readOnly={locked || sourceChanged}
          onChange={(e) => { setDraft(e.target.value); setDirty(e.target.value !== doc.draft); setChecked(false) }} />
        {!readonly && <div className="row">
          <button className="btn" disabled={locked || !draftChanged || !draft.trim() || sourceChanged} onClick={() => save('edit')}>수정본 저장</button>
          <label className="row"><input type="checkbox" checked={checked} disabled={locked || sourceChanged || draftChanged}
            onChange={(e) => setChecked(e.target.checked)} />저장한 문안을 검토했습니다</label>
          <Act disabled={locked || !checked || sourceChanged || draftChanged} done="문안을 복사했습니다."
            run={() => navigator.clipboard.writeText(draft)}>문안 복사</Act>
        </div>}
        <small>복사한 문안은 직접 전달하세요. 자동 발송이나 계약 확정은 하지 않습니다.</small>
      </Panel>
    </>}
  </div>
}

