// 등록된 모든 에이전트가 똑같이 통과해야 하는 시험. 새 규칙에는 fixtures.ts의 기록 예시가 필요하다.
import { assert, test } from 'orca/testing'
import { rules } from './agents'
import { fixtures } from './fixtures'
import { setup } from './harness'

const LATER = () => {
  const t = new Date(Date.now() + 2 * 60 * 60_000)
  return `try again at ${t.getHours() % 12 || 12}:${String(t.getMinutes()).padStart(2, '0')} ${t.getHours() < 12 ? 'AM' : 'PM'}`
}

test('모든 규칙에 기록 예시가 있다', () => {
  assert.deepEqual(rules.map((r) => r.id).sort(), Object.keys(fixtures).sort())
})

for (const { id } of rules) {
  const f = fixtures[id]
  const next = ['claude', 'codex'].find((other) => other !== id)!

  test(`${id}: 한도에 걸리면 다른 에이전트에 한 번만 넘긴다`, async () => {
    const t = await setup()
    t.write(id, 'a', f.open('s1') + f.ask('로그인 화면을 고쳐줘') + f.limit())
    await t.scan()
    await t.scan()
    t.append(id, 'a', f.ask('계속') + f.limit())
    await t.scan()
    assert.equal(t.launches.length, 1)
    assert.equal(t.launches[0].agent, next)
    assert.equal(t.launches[0].workspaceId, 'w1')
    assert.match(t.launches[0].prompt, /로그인 화면을 고쳐줘/)
    assert.ok(!/environment_context|system-reminder/.test(t.launches[0].prompt))
    await t.end()
  })

  test(`${id}: 한도가 아닌 기록은 넘기지 않는다`, async () => {
    const t = await setup()
    const quote = '"error":"rate_limit" "codex_error_info":"usage_limit_exceeded" You\'ve hit your limit · resets 1am'
    t.write(id, 'ok', f.open('s1') + f.ask('a') + f.done())
    t.write(id, 'quote', f.open('s2') + f.ask(quote) + f.done())
    t.write(id, 'elsewhere', f.open('s3', 'C:\\work\\demo-2') + f.ask('a') + f.limit())
    t.write(id, 'retried', f.open('s4') + f.ask('a') + f.limit() + f.ask('다시'))
    t.write(id, 'error', f.open('s5') + f.ask('a') + f.otherError())
    f.notByUser('s6').forEach((text, i) => t.write(id, `n${i}`, text))
    await t.scan()
    assert.equal(t.launches.length, 0)
    await t.end()
  })

  test(`${id}: 오래된 오류와 처음 켜기 전 오류는 넘기지 않는다`, async () => {
    for (const [storage, age] of [[{}, 5_000], [{ since: 1 }, 3 * 60 * 60_000]] as const) {
      const t = await setup({ storage })
      t.write(id, 'a', f.open('s1') + f.ask('a') + f.limit(Date.now() - age))
      await t.scan()
      assert.equal(t.launches.length, 0)
      await t.end()
    }
  })

  test(`${id}: 이어받을 상대도 한도면 떠넘기지 않고, 풀리면 넘긴다`, async () => {
    const t = await setup()
    t.write(id, 'a', f.open('s1') + f.ask('a') + f.limit(undefined, `limit ${LATER()} resets`))
    const other = fixtures[next]
    t.write(next, 'b', other.open('s2') + other.ask('b') + other.limit(undefined, `limit ${LATER()} resets`))
    await t.scan()
    await t.scan()
    assert.equal(t.launches.length, 0)
    assert.equal(t.notices(), 2)
    t.append(next, 'b', other.ask('c') + other.done(Date.now() + 1_000))
    await t.scan()
    assert.equal(t.launches.length, 1)
    assert.equal(t.launches[0].agent, next)
    await t.end()
  })

  test(`${id}: 쓰는 중인 줄은 완성된 뒤 읽는다`, async () => {
    const t = await setup()
    const head = f.open('s1') + f.ask('a')
    const line = f.limit()
    t.write(id, 'a', head + line.slice(0, 40))
    await t.scan()
    assert.equal(t.launches.length, 0)
    t.append(id, 'a', line.slice(40))
    await t.scan()
    assert.equal(t.launches.length, 1)
    await t.end()
  })

  test(`${id}: 다시 켜도 넘긴 세션은 건너뛰고, 정상 작업 뒤의 새 한도는 넘긴다`, async () => {
    const at = Date.now() - 30_000
    const t = await setup({ storage: { since: at - 60_000, handled: { s1: at } } })
    t.write(id, 'a', f.open('s1') + f.ask('a') + f.limit(at - 1_000))
    await t.scan()
    assert.equal(t.launches.length, 0)
    t.append(id, 'a', f.ask('b') + f.done(at + 5_000) + f.ask('c') + f.limit())
    await t.scan()
    assert.equal(t.launches.length, 1)
    await t.end()
  })
}
