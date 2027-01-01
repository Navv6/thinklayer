import { rmSync } from 'node:fs'
import { join } from 'node:path'
import { assert, test } from 'orca/testing'
import { rules } from './agents'
import { fixtures } from './fixtures'
import { setup } from './harness'
import { NotStarted, selector } from './launch'
import { resetTime } from './session'

const { codex, claude } = fixtures
const agent = (state: string, sessionId: string | null = null) => ({ terminalId: null, title: null, agent: 'x', state, stateStartedAt: 1, sessionId })
const stuck = (id = 's1') => codex.open(id) + codex.ask('로그인 화면을 고쳐줘') + codex.limit()

test('규칙이 없는 새 에이전트도 설정 순서에 넣으면 이어받는다', async () => {
  const t = await setup({ settings: { agents: 'Gemini, claude' } })
  t.write('codex', 'a', stuck())
  await t.scan()
  assert.deepEqual(t.launches.map((l) => l.agent), ['gemini'])
  await t.end()
})

test('시작되지 않은 것이 확실하면 다음 에이전트로, 불확실하면 멈추고 알린다', async () => {
  const sure = await setup({ settings: { agents: 'gemini, claude' }, fail: (a) => (a === 'gemini' ? new NotStarted('not_installed') : undefined) })
  sure.write('codex', 'a', stuck())
  await sure.scan()
  assert.deepEqual(sure.launches.map((l) => l.agent), ['gemini', 'claude'])
  await sure.end()
  const unsure = await setup({ settings: { agents: 'gemini, claude' }, fail: () => new Error('runtime_timeout') })
  unsure.write('codex', 'a', stuck())
  await unsure.scan()
  await unsure.scan()
  assert.deepEqual(unsure.launches.map((l) => l.agent), ['gemini'])
  assert.equal(unsure.notices(), 1)
  await unsure.end()
})

test('여러 번 넘어가도 첫 요청과 모든 세션 기록이 남고 같은 기준을 받는다', async () => {
  const first = await setup()
  first.write('codex', 'a', codex.open('s1') + codex.ask('목표: 결제 화면') + codex.ask('버튼은 파란색') + codex.limit())
  await first.scan()
  const storage = first.host.data().storage as any
  const handedOver = first.launches[0].prompt
  await first.end()

  // 1분 뒤 이어받은 Claude도 멈춘 상황. Codex의 한도는 풀렸다.
  storage.launches[0].at -= 120_000
  const second = await setup({ storage })
  second.write('claude', 'b', claude.open('s2') + claude.ask(handedOver) + claude.ask('글자는 크게') + claude.limit())
  await second.scan()
  assert.equal(second.launches.length, 1)
  const { agent: to, prompt } = second.launches[0]
  assert.equal(to, 'codex')
  for (const text of ['[1] 목표: 결제 화면', '[2] 버튼은 파란색', '[3] 글자는 크게', 'Codex s1:', 'Claude Code s2:']) assert.ok(prompt.includes(text), text)
  assert.equal(prompt.split('[자동 인계').length, 2)
  const rulesOf = (p: string) => p.slice(p.indexOf('시작할 때:'))
  assert.equal(rulesOf(prompt), rulesOf(handedOver))
  await second.end()
})

test('긴 대화도 첫 요청을 남기고 Windows 명령 길이를 넘지 않는다', async () => {
  const t = await setup()
  const asks = Array.from({ length: 12 }, (_, i) => codex.ask(`요청${i} ${'가'.repeat(9_000)}`)).join('')
  t.write('codex', 'a', codex.open('s1') + asks + codex.limit())
  await t.scan()
  assert.match(t.launches[0].prompt, /\[1\] 요청0 /)
  assert.match(t.launches[0].prompt, /\[5\] 요청11 /)
  assert.ok(t.launches[0].prompt.length < 24_000)
  await t.end()
})

test('다른 에이전트가 일하는 동안 기다리고, 멈춘 세션 자신은 세지 않는다', async () => {
  const t = await setup()
  t.host.respond('agents.list', { agents: [agent('working', 'other')] })
  t.write('codex', 'a', stuck())
  await t.scan()
  await t.scan()
  assert.equal(t.launches.length, 0)
  assert.equal(t.notices(), 1)
  t.host.respond('agents.list', { agents: [agent('blocked', 's1'), agent('done', 'other')] })
  await t.scan()
  assert.equal(t.launches.length, 1)
  await t.end()
})

test('한 작업 공간에서 두 세션이 함께 멈춰도 동시에 띄우지 않고, 하루 상한을 지킨다', async () => {
  const t = await setup()
  t.write('codex', 'a', stuck('s1'))
  t.write('codex', 'b', stuck('s2'))
  await t.scan()
  assert.equal(t.launches.length, 1)
  await t.end()
  const old = Array.from({ length: 12 }, () => ({ workspace: 'w1', at: Date.now() - 120_000 }))
  const full = await setup({ storage: { since: Date.now() - 60_000, launches: old } })
  full.write('codex', 'a', stuck())
  await full.scan()
  assert.equal(full.launches.length, 0)
  assert.equal(full.notices(), 1)
  await full.end()
})

test('꺼 두면 넘기지 않고, 세션 폴더가 없으면 경고한다', async () => {
  const off = await setup({ settings: { enabled: false } })
  off.write('codex', 'a', stuck())
  await off.scan()
  assert.equal(off.launches.length, 0)
  await off.end()
  const none = await setup()
  for (const rule of rules) rmSync(join(rule.root()), { recursive: true })
  assert.match(String(await none.scan()), /세션 폴더가 없음/)
  await none.end()
})

test('한도가 풀리는 시각을 읽는다', () => {
  const at = new Date(2027, 0, 1, 12, 0).getTime()
  const time = (...a: [number, number, number, number, number]) => new Date(...a).getTime()
  assert.equal(resetTime('or try again at 3:37 PM.', at), time(2027, 0, 1, 15, 37))
  assert.equal(resetTime("You've hit your limit · resets 1am (Asia/Seoul)", at), time(2027, 0, 2, 1, 0))
  assert.equal(resetTime('resets Jan 5, 9am', at), time(2027, 0, 5, 9, 0))
  assert.equal(resetTime('try again at Jan 7th, 2027 8:04 AM.', at), time(2027, 0, 7, 8, 4))
  assert.equal(resetTime('limit', at), at + 5 * 60 * 60_000)
})

test('Orca가 준 작업 공간 id를 CLI 선택자로 그대로 쓴다', () => {
  assert.equal(selector('identity:wt2:local:abc'), 'identity:wt2:local:abc')
  assert.equal(selector('folder:abc'), 'folder:abc')
  assert.equal(selector('repo::C:/work/demo'), 'id:repo::C:/work/demo')
})
