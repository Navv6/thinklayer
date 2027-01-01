export const won = (n: number | null | undefined) => (n == null ? '미정' : `${n.toLocaleString('ko-KR')}원`)
export const signedWon = (n: number) => `${n > 0 ? '+' : n < 0 ? '−' : ''}${Math.abs(n).toLocaleString('ko-KR')}원`
export const hrs = (n: number | null | undefined) => (n == null ? '미정' : `${(Math.round(n * 10) / 10).toLocaleString('ko-KR')}시간`)
export const signedHrs = (n: number) => `${n > 0 ? '+' : n < 0 ? '−' : ''}${hrs(Math.abs(n))}`

const TZ = 'Asia/Seoul'
const f = (o: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat('ko-KR', { timeZone: TZ, ...o })
const D = f({ month: 'long', day: 'numeric' })
const DT = f({ month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })
const T = f({ hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })
export const day = (s: string | null | undefined) => (s ? D.format(new Date(s.length === 10 ? `${s}T00:00:00+09:00` : s)) : '없음')
export const dayTime = (s: string) => DT.format(new Date(s))
export const clock = (s: string) => T.format(new Date(s))
export const minutes = (m: number) => `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`
/** 서울 날짜 YYYY-MM-DD */
export const ymd = (d = new Date()) => new Intl.DateTimeFormat('en-CA', { timeZone: TZ }).format(d)
/** datetime-local 입력값은 서울 시각으로 다룬다 */
export const toLocal = (s: string) => new Date(new Date(s).getTime() + 9 * 3600_000).toISOString().slice(0, 16)
export const fromLocal = (s: string) => `${s}:00+09:00`
export const addDays = (s: string, n: number) => new Date(Date.parse(`${s}T00:00:00Z`) + n * 86_400_000).toISOString().slice(0, 10)

export const STATUS: Record<string, string> = {
  plan: '계획', develop: '개발', verify: '검수', done: '완료', review: '검토', proposal: '제안', agreed: '합의', deliver: '납품', accepted: '인수', retro: '회고', lost: '수주 실패', stopped: '중단',
}
export const CLOSED = ['done', 'accepted', 'retro', 'lost', 'stopped']
export const FLOW: Record<string, string[]> = {
  internal: ['plan', 'develop', 'verify', 'done'], simulation: ['review', 'proposal', 'agreed', 'develop', 'verify', 'deliver', 'accepted', 'retro'],
}
export const CHANGE: Record<string, string> = { pending: '결정 대기', held: '보류', quoted: '고객 답변 대기', agreed: '합의', rejected: '거절', expired: '기한 지남' }
export const CATEGORY: Record<string, string> = { sales: '영업', meeting: '미팅', build: '구현', review: '검수', rework: '재작업', delivery: '납품', support: '지원', operations: '공통 운영' }
export const COST: Record<string, string> = { subscription: '구독', metered: '사용량 과금', infra: '인프라', other: '기타' }
export const RECEIPT: Record<string, string> = { unknown: '미확인', tax_invoice: '세금계산서', card: '카드 전표', cash: '현금영수증', foreign: '해외 영수증', none: '없음' }
export const TASK: Record<string, string> = { todo: '할 일', doing: '진행 중', blocked: '막힘', done: '완료' }
export const ENV: Record<string, string> = { manual: '직접 작업', A: 'A · 단일 에이전트', B: 'B · ORCA', C: 'C · ORCA+ThinkLayer' }
export const RESULT: Record<string, string> = { done: '완료', interrupted: '중단', handed_off: '인계', failed: '실패' }
/** 자동으로 모은 실행의 결과. 직접 적는 결과(RESULT)보다 종류가 많다 */
export const AGENT_RESULT: Record<string, string> = { ...RESULT, running: '진행 중', limit: '한도 도달', blocked: '막힘', unverified: '검증 남음', open: '이어서 진행', unrecorded: '기록 없음' }
export const AGENT: Record<string, string> = { claude: 'Claude Code', codex: 'Codex' }
export const ENGINE_STATUS: Record<string, string> = { running: '진행 중', succeeded: '검증 통과', unverified: '검증 남음', failed: '실패', blocked: '막힘', handed_off: '인계', cancelled: '취소' }
export const TOUCH: Record<string, string> = { approval: '승인', question: '질문', recovery: '복구' }
export const BLOCK: Record<string, string> = { available: '작업 가능', work: '본업', sleep: '수면', exercise: '운동', personal: '개인 일정' }
export const DOW = ['월', '화', '수', '목', '금', '토', '일']
const ENTITY: Record<string, string> = { proposal_draft: '외주 초안', run: '실행', requirements: '요구사항', tasks: '작업', sessions: '에이전트 세션', interventions: '개입', decisions: '결정', costs: '비용', fixed_costs: '월 고정비', tests: '검증', changes: '변경 요청', artifacts: '산출물', evaluations: '채점', time: '시간', settings: '설정' }
const ACTION: Record<string, string> = {
  create: '추가', update: '수정', status: '상태 변경', accept: '인수', pass: '통과', fail: '실패', stop: '종료', manual: '직접 추가', hold: '보류', reject: '거절', reopen: '다시 열기', quote: '견적 저장',
  agree: '합의 요청', agreed: '합의', expired: '기한 지남', replicate: '재실험 생성', unblind: '해설 열람', paused_on: '일시정지', paused_off: '재개', customer_wait_on: '고객 대기 시작', customer_wait_off: '고객 대기 종료',
}
export const activity = (a: { entity: string; action: string; after: Record<string, unknown> | null }) =>
  `${ENTITY[a.entity] ?? a.entity} ${ACTION[a.action] ?? a.action}${a.action === 'status' ? `: ${STATUS[String(a.after?.status)]}` : ''}`
