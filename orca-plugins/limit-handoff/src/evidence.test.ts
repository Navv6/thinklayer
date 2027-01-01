import { assert, test } from 'orca/testing'
import { rules } from './agents'
import { fixtures } from './fixtures'
import { setup } from './harness'
import { EVIDENCE } from './session'

const HANDED = '[자동 인계 abc] 이어서 끝내'
const MINUTE = 60_000
const finish = { project: 'p', run_id: 1, status: 'unverified', summary: '요약', next_step: '다음' }

for (const { id } of rules) {
  const f = fixtures[id]
  /** 턴 하나. 끝난 시각과 같은 시각의 Orca 대화도 만든다. */
  const turn = async (t: Awaited<ReturnType<typeof setup>>, ask: string, ...rows: (() => string)[]) => {
    const body = f.open('s1', t.demo) + f.ask(ask) + rows.map((row) => row()).join('')
    const end = Date.now()
    t.write(id, 'a', body + f.done(end))
    t.chats.push({ orcaId: 'o1', agent: id, path: t.demo, state: 'done', endedAt: end + 15 }, { orcaId: 'o2', agent: id, path: t.demo, state: 'done', endedAt: end - 60_000 })
  }

  test(`${id}: 파일을 바꾸고 기록하지 않으면 한 번 요청하고, 그래도 없으면 표시한다`, async () => {
    const t = await setup()
    await turn(t, HANDED, () => f.edit())
    await t.scan()
    await t.scan()
    assert.deepEqual(t.told.map((x) => x.orcaId), ['o1'])
    assert.ok(t.told[0].text.startsWith(EVIDENCE))
    assert.equal(t.notices(), 0)
    await new Promise((r) => setTimeout(r, 5))
    t.append(id, 'a', f.ask(t.told[0].text) + f.done())
    await t.scan()
    await t.scan()
    assert.equal(t.told.length, 1)
    assert.equal(t.notices(), 1)
    assert.match(JSON.stringify(t.host.callsOf('statusBar.update').at(-1)), /근거 없음 1/)
    // 나중에라도 기록하면 표시를 지운다
    await new Promise((r) => setTimeout(r, 5))
    t.append(id, 'a', f.tool('finish_run', finish) + f.done())
    await t.scan()
    assert.match(JSON.stringify(t.host.callsOf('statusBar.update').at(-1)), /자동 인계 켜짐/)
    await t.end()
  })

  test(`${id}: 기록했거나 파일을 바꾸지 않았으면 요청하지 않는다`, async () => {
    for (const rows of [[() => f.edit(), () => f.tool('finish_run', finish)], []]) {
      const t = await setup()
      await turn(t, HANDED, ...rows)
      await t.scan()
      assert.equal(t.told.length, 0)
      await t.end()
    }
  })

  test(`${id}: 거부된 finish_run은 기록으로 보지 않고, 셸로 바꾼 파일도 찾는다`, async () => {
    const refused = await setup()
    await turn(refused, HANDED, () => f.edit(), () => f.tool('finish_run', finish, {}, true))
    await refused.scan()
    assert.equal(refused.told.length, 1)
    await refused.end()
    const shell = await setup()
    shell.shell.changed = true
    await turn(shell, HANDED)
    await shell.scan()
    assert.equal(shell.told.length, 1)
    await shell.end()
  })

  test(`${id}: 반복 실패로 막히면 맡지 않은 에이전트에게 시도한 방법과 함께 넘긴다`, async () => {
    const blocked = { ...finish, status: 'blocked', summary: '대기 시간을 늘려 봄', next_step: '가짜 시계 사용' }
    const t = await setup()
    await turn(t, '시험을 고쳐줘', () => f.tool('record_event', { project: 'p' }, { id: 9, hand_off: true }), () => f.tool('finish_run', blocked))
    await t.scan()
    await t.scan()
    assert.equal(t.launches.length, 1)
    assert.notEqual(t.launches[0].agent, id)
    for (const text of ['같은 실패를 반복해', '대기 시간을 늘려 봄', '가짜 시계 사용', '[1] 시험을 고쳐줘']) assert.ok(t.launches[0].prompt.includes(text), text)
    // 이어받은 에이전트도 막히면 되돌려 보내지 않고 사람에게 알린다
    const other = t.launches[0].agent
    const g = fixtures[other]
    const storage = t.host.data().storage as any
    const prompt = t.launches[0].prompt
    await t.end()
    storage.launches[0].at -= 120_000
    const u = await setup({ storage })
    u.write(other, 'b', g.open('s2', u.demo) + g.ask(prompt) + g.tool('record_event', { project: 'p' }, { id: 10, hand_off: true }) + g.tool('finish_run', blocked) + g.done())
    await u.scan()
    await u.scan()
    assert.equal(u.launches.length, 0)
    assert.equal(u.notices(), 1)
    assert.match(JSON.stringify(u.host.callsOf('notifications.show')[0]), /사람의 결정 필요/)
    await u.end()
  })

  test(`${id}: 반복 실패가 아닌 막힘은 사람의 답을 기다린다`, async () => {
    const t = await setup()
    await turn(t, '배포해줘', () => f.tool('finish_run', { ...finish, status: 'blocked' }))
    await t.scan()
    assert.equal(t.launches.length, 0)
    await t.end()
  })
}

test('사람이 이끄는 대화는 10분 기다리고, 기록을 요구하지 않는 저장소와 꺼 둔 설정은 건너뛴다', async () => {
  const f = fixtures.codex
  const soon = await setup()
  soon.write('codex', 'a', f.open('s1', soon.demo) + f.ask('고쳐줘') + f.edit() + f.done())
  await soon.scan()
  assert.equal(soon.told.length, 0)
  await soon.end()
  const late = await setup({ storage: { since: Date.now() - 60 * MINUTE } })
  const at = (text: string, ago: number) => text.replace(/"timestamp":"[^"]+"/g, `"timestamp":"${new Date(Date.now() - ago).toISOString()}"`)
  const end = Date.now() - 11 * MINUTE
  late.write('codex', 'a', f.open('s1', late.demo) + at(f.ask('고쳐줘'), 13 * MINUTE) + at(f.edit(), 12 * MINUTE) + f.done(end))
  late.chats.push({ orcaId: 'o1', agent: 'codex', path: late.demo, state: 'done', endedAt: end })
  await late.scan()
  assert.equal(late.told.length, 1)
  await late.end()
  for (const options of [{ guide: '규칙 없음' }, { settings: { evidence: false } }]) {
    const t = await setup(options)
    t.write('codex', 'a', f.open('s1', t.demo) + f.ask(HANDED) + f.edit() + f.done())
    await t.scan()
    assert.equal(t.told.length, 0)
    await t.end()
  }
})

test('어느 대화인지 확실하지 않으면 보내지 않고 바로 표시한다', async () => {
  const f = fixtures.codex
  const t = await setup()
  t.write('codex', 'a', f.open('s1', t.demo) + f.ask(HANDED) + f.edit() + f.done())
  await t.scan()
  await t.scan()
  assert.equal(t.told.length, 0)
  assert.equal(t.notices(), 1)
  await t.end()
})

test('다른 작업 공간의 대화에는 요청하지 않는다', async () => {
  const f = fixtures.codex
  const t = await setup()
  const end = Date.now()
  t.write('codex', 'a', f.open('s1', t.demo) + f.ask(HANDED) + f.edit() + f.done(end))
  t.chats.push({ orcaId: 'wrong', agent: 'codex', path: 'C:/work/other', state: 'done', endedAt: end })
  await t.scan()
  assert.equal(t.told.length, 0)
  await t.end()
})

const BLOCKED = { ...finish, status: 'blocked', summary: '요약', next_step: '다른 방법' }
const repeat = { id: 9, hand_off: true }
const ago = (text: string, ms: number) => text.replace(/"timestamp":"[^"]+"/g, `"timestamp":"${new Date(Date.now() - ms).toISOString()}"`)

test('반복 실패 신호는 그 실행을 막힘으로 끝냈을 때만 쓴다', async () => {
  const f = fixtures.codex
  for (const [failed, finished, count] of [[{ run_id: 1 }, 2, 0], [{ run_id: 1 }, 1, 1], [{ project: 'p' }, 2, 1], [{ project: 'other' }, 2, 0]] as const) {
    const t = await setup()
    t.write('codex', 'a', f.open('s1', t.demo) + f.ask('고쳐줘') + f.tool('record_event', failed, repeat) + f.tool('finish_run', { ...BLOCKED, run_id: finished }) + f.done())
    await t.scan()
    assert.equal(t.launches.length, count)
    await t.end()
  }
})

test('한도로 넘겼던 에이전트는 반복 실패를 다시 맡을 수 있다', async () => {
  const f = fixtures.codex
  const chain = [{ agent: 'claude', id: 'c1', file: 'c1.jsonl' }]
  const t = await setup({ storage: { since: Date.now() - MINUTE, briefs: { abc: { at: Date.now(), requests: ['고쳐줘'], chain } } } })
  t.write('codex', 'a', f.open('s1', t.demo) + f.ask(HANDED) + f.tool('record_event', { run_id: 1 }, repeat) + f.tool('finish_run', BLOCKED) + f.done())
  await t.scan()
  assert.deepEqual(t.launches.map((l) => l.agent), ['claude'])
  await t.end()
})

test('반복 실패는 하루 상한과 두 시간 제한에 걸리지 않는다', async () => {
  const f = fixtures.codex
  const launches = Array.from({ length: 12 }, () => ({ workspace: 'w2', at: Date.now() - 3 * MINUTE }))
  const t = await setup({ storage: { since: Date.now() - 240 * MINUTE, launches } })
  t.write('codex', 'a', f.open('s1', t.demo) + ago(f.ask('고쳐줘') + f.tool('record_event', { run_id: 1 }, repeat) + f.tool('finish_run', BLOCKED), 125 * MINUTE) + f.done(Date.now() - 125 * MINUTE))
  await t.scan()
  assert.equal(t.launches.length, 1)
  await t.end()
})
