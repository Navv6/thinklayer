import { expect, test, type APIRequestContext, type Page } from '@playwright/test'
import { readFile } from 'node:fs/promises'

test.describe.configure({ mode: 'serial' })
const call = async (r: APIRequestContext, method: string, path: string, data: object = {}) => {
  const res = await r.fetch(`/api${path}`, { method, data })
  expect(res.ok(), `${path} ${await res.text()}`).toBeTruthy()
  return res.json()
}
const pressed = (page: Page, name: string) => page.getByRole('button', { name, exact: true })
const tab = (page: Page, name: string) => page.getByRole('navigation', { name: '프로젝트 화면' }).getByRole('link', { name, exact: true }).click()

test('빈 상태에서 일반 프로젝트를 만들고 새로고침 뒤에도 타이머가 이어진다', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByText('진행 중인 프로젝트가 없습니다.')).toBeVisible()
  await expect(page.getByRole('link', { name: '모의 외주' })).toHaveCount(0)
  await page.getByRole('link', { name: '새 프로젝트' }).first().click()
  await page.getByLabel('이름').fill('문서 정리 도구')
  await page.getByLabel(/목표 직접시간/).fill('3')
  await pressed(page, '만들기').click()
  await expect(page.getByRole('heading', { name: '문서 정리 도구' })).toBeVisible()
  await pressed(page, '개발 시작').click()
  await page.locator('.runhead').getByRole('button', { name: '시간 기록' }).click()
  await pressed(page, '시작').click()
  await expect(page.locator('.topbar .timer')).toContainText('문서 정리 도구')
  await page.reload()
  await expect(page.locator('.topbar .timer')).toContainText('문서 정리 도구')
  await page.locator('.topbar').getByRole('button', { name: '타이머 종료' }).click()
  await expect(page.locator('.timer')).toHaveCount(0)
})

test('저장에 실패하면 입력이 남고 다시 시도할 수 있다', async ({ page }) => {
  await page.goto('/projects/1?tab=plan')
  await pressed(page, '작업 추가').click()
  await page.getByLabel('작업', { exact: true }).fill('목차 만들기')
  await page.route('**/api/runs/*/tasks', (r) => r.abort())
  await pressed(page, '저장').click()
  await expect(page.getByRole('dialog').getByRole('alert')).toContainText('연결하지 못했습니다')
  await expect(page.getByLabel('작업', { exact: true })).toHaveValue('목차 만들기')
  await page.unroute('**/api/runs/*/tasks')
  await pressed(page, '저장').click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(page.getByText('목차 만들기')).toBeVisible()
})

test('연결이 끊겨도 보던 내용이 남고 다시 읽을 수 있다', async ({ page }) => {
  await page.goto('/projects')
  await expect(page.getByRole('link', { name: '문서 정리 도구' })).toBeVisible()
  await page.route('**/api/projects?*', (r) => r.abort())
  await page.goto('/inbox')
  await page.getByRole('navigation', { name: '주 메뉴' }).first().getByRole('link', { name: '프로젝트' }).click()
  await expect(page.locator('main').getByRole('alert')).toContainText('연결하지 못했습니다')
  await page.unroute('**/api/projects?*')
  await pressed(page, '다시 시도').click()
  await expect(page.getByRole('link', { name: '문서 정리 도구' })).toBeVisible()
})

test('모의 외주를 의뢰부터 인수까지 화면에서 끝낸다', async ({ page }) => {
  await page.goto('/settings')
  await pressed(page, '켜기').click()
  await page.getByRole('link', { name: '모의 외주 보기' }).click()
  await page.getByRole('link', { name: '모의 외주 시작' }).first().click()
  await pressed(page, '다음').click()
  await page.getByLabel('작업 환경').selectOption('A')
  await pressed(page, '다음').click()
  await expect(page.getByText('3,000,000원, 14일')).toBeVisible()
  await pressed(page, '시작').click()

  await page.getByLabel('메시지').fill('규격 상한과 같은 값은 합격인가요?')
  await pressed(page, '보내기').click()
  await expect(page.getByText(/같은 값은 합격이에요/)).toBeVisible()
  await expect(page.getByLabel('메시지')).toHaveValue('')

  await tab(page, '요구사항')
  await pressed(page, '요구사항 추가').click()
  await page.getByLabel('요구사항', { exact: true }).fill('경계값은 합격')
  await pressed(page, '저장').click()
  await tab(page, '개요')
  for (const name of ['제안 단계로', '요구사항과 금액 합의', '개발 시작']) await pressed(page, name).click()
  await expect(page.locator('.runhead').getByText('개발', { exact: true }).first()).toBeVisible()

  await tab(page, '대화')
  await pressed(page, '다음 사건으로 이동').click()
  await expect(page.locator('.runhead')).toContainText('7일차')
  await expect(page.locator('.runhead')).toContainText('직접 0시간')

  // 키보드만으로 변경 요청을 합의한다
  await page.goto('/inbox')
  const agree = pressed(page, '조건 확인하고 합의')
  await agree.focus()
  await page.keyboard.press('Enter')
  await expect(page.getByRole('dialog')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(agree).toBeFocused()
  await page.keyboard.press('Enter')
  await page.getByLabel('추가 금액(원)').focus()
  await page.keyboard.press('Enter')
  await expect(page.getByRole('dialog')).toContainText('3,800,000원')
  await expect(page.getByRole('dialog')).toContainText('+10시간')
  await pressed(page, '고객에게 보내기').focus()
  await page.keyboard.press('Enter')
  await expect(page.getByText('지금 결정할 일이 없습니다.')).toBeVisible()

  const run = (await call(page.request, 'GET', '/projects?show=simulation'))[0]
  await page.goto(`/projects/${run.project_id}?run=${run.id}&tab=tests`)
  await pressed(page, '검증 항목 추가').click()
  await page.getByLabel('확인할 것').fill('경계값 20건 확인')
  await page.getByRole('dialog').getByLabel('요구사항').selectOption({ label: '경계값은 합격' })
  await pressed(page, '저장').click()
  await pressed(page, '결과 기록').click()
  await pressed(page, '저장').click()
  await expect(page.getByRole('dialog').getByRole('alert')).toContainText('증거')
  await page.getByLabel(/^증거/).fill('비교표 1장')
  await pressed(page, '저장').click()
  await expect(page.getByRole('heading', { name: '필수 검증 1 / 1 통과' })).toBeVisible()

  await tab(page, '납품')
  const upload = async (text: string) => {
    await page.getByLabel('CSV 파일').setInputFiles({ name: 'result.csv', mimeType: 'text/csv', buffer: Buffer.from(text) })
    await expect(page.getByText('올렸습니다.')).toBeVisible()
    await pressed(page, '최신 CSV 채점').click()
  }
  const good = await answers(page.request, run.id)
  await upload(good.replace('불합격', '합격'))
  await expect(page.locator('.kv').getByText('판정 틀림')).toBeVisible()
  await tab(page, '개요')
  await pressed(page, '검수로 보내기').click()
  await pressed(page, '납품').click()
  await tab(page, '납품')
  await expect(pressed(page, '인수')).toBeDisabled()
  await page.waitForTimeout(4200) // 앞선 '올렸습니다' 알림이 사라질 때까지
  await upload(good)
  // 합의로 늘어난 범위도 검증해야 인수할 수 있다
  await expect(page.locator('.notice.warn')).toContainText('월별 불량률 차트와 거래처별 일괄 출력')
  await expect(pressed(page, '인수')).toBeDisabled()
  const d = await call(page.request, 'GET', `/projects/${run.project_id}?run=${run.id}`)
  const extra = await call(page.request, 'POST', `/runs/${run.id}/tests`, { title: '차트와 일괄 출력', requirement_id: d.requirements.at(-1).id })
  await call(page.request, 'POST', `/tests/${extra.id}/results`, { result: 'pass', evidence: '화면 캡처', reviewer: '나' })
  await page.reload()
  await expect(pressed(page, '인수')).toBeEnabled()
  await pressed(page, '인수').click()
  await expect(page.getByRole('dialog')).toContainText('3,800,000원')
  await pressed(page, '인수 확정').click()
  await expect(page.getByText('끝난 실행입니다. 내용은 볼 수 있습니다.')).toBeVisible()
  await page.goto('/?show=simulation')
  await expect(page.locator('.stats')).toContainText('3,800,000원')
})

/** 받은 자료와 고객이 알려준 규칙만으로 결과표를 만든다. */
async function answers(r: APIRequestContext, id: number) {
  const rows = async (name: string) => {
    const [head, ...body] = (await (await r.get(`/api/runs/${id}/files/${name}`)).text()).replace('\ufeff', '').trim().split(/\r?\n/).map((l) => l.split(','))
    return body.map((c) => Object.fromEntries(head.map((h, i) => [h, c[i]])))
  }
  const spec = new Map((await rows('products.csv')).map((p) => [p.product_id, p]))
  const seen = new Map<string, number>()
  return ['product_id,lot,revision,result', ...(await rows('measurements.csv')).map((m) => {
    const p = spec.get(m.product_id)!
    const k = `${m.product_id}/${m.lot}`
    seen.set(k, (seen.get(k) ?? 0) + 1)
    const v = m.value === '' ? '발행금지' : +m.value >= +p.lower && +m.value <= +p.upper ? '합격' : '불합격'
    return [m.product_id, m.lot, seen.get(k), v].join(',')
  })].join('\n')
}

test('휴대폰 360px에서 넘치지 않고 변경 요청을 처리한다', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 740 })
  const r = await call(page.request, 'POST', '/projects', { title: '아주 긴 이름의 모의 외주 프로젝트로 줄바꿈을 확인한다', kind: 'simulation', customer_mode: 'scenario', scenario_key: 'EXT-001' })
  await call(page.request, 'POST', `/runs/${r.run_id}/requirements`, { title: '요구사항' })
  for (const to of ['proposal', 'agreed', 'develop']) await call(page.request, 'POST', `/runs/${r.run_id}/status`, { to })
  const d = await call(page.request, 'GET', `/projects/${r.project_id}`)
  await call(page.request, 'POST', `/runs/${r.run_id}/advance`, { from_day: 0, from_event: d.event_no })
  await call(page.request, 'POST', '/demo')
  const tabs = ['overview', 'requirements', 'chat', 'plan', 'develop', 'decisions', 'tests', 'delivery', 'profit', 'retro'].map((t) => `/projects/${r.project_id}?run=${r.run_id}&tab=${t}`)
  for (const path of ['/', '/?show=demo&period=30d', '/inbox', '/calendar', '/projects', '/projects?show=demo&view=board', '/projects/new', '/lab', '/lab/new', '/benchmarks', '/analytics?show=demo', '/costs', '/settings', '/more', ...tabs]) {
    await page.goto(path)
    await page.waitForLoadState('networkidle')
    expect(await page.evaluate(() => document.documentElement.scrollWidth), path).toBeLessThanOrEqual(360)
    const small = await page.locator('button:visible, a.btn:visible').evaluateAll((els) => els.filter((e) => !e.closest('.cols') && e.getBoundingClientRect().height < 24).map((e) => e.textContent))
    expect(small, path).toEqual([])
  }
  await page.goto('/')
  await page.getByRole('navigation', { name: '주 메뉴' }).last().getByRole('link', { name: /받은 요청/ }).click()
  await pressed(page, '보류').click()
  await page.getByLabel('이유').fill('본업이 끝나고 확인')
  await page.getByRole('dialog').getByRole('button', { name: '보류' }).click()
  await expect(page.getByText('이유: 본업이 끝나고 확인')).toBeVisible()
})

test('시간표를 만들고 두 실행을 비교한다', async ({ page }) => {
  await page.goto('/calendar')
  await pressed(page, '시간표 고치기').click()
  await pressed(page, '목록에 추가').click()
  await page.getByLabel('종류').selectOption('sleep')
  await page.getByLabel('시작').fill('22:00')
  await page.getByLabel('종료').fill('06:00')
  await pressed(page, '목록에 추가').click()
  await pressed(page, '시간표 저장').click()
  await expect(page.locator('.week section').first()).toContainText('19:00~22:00')
  await page.goto('/benchmarks')
  const boxes = page.getByRole('checkbox')
  await boxes.nth(0).check()
  await boxes.nth(1).check()
  await pressed(page, '고른 2개 비교').click()
  await expect(page.getByRole('row', { name: /절감 시간/ })).toContainText('미산정')
  const [csv] = await Promise.all([page.waitForEvent('download'), page.getByRole('link', { name: 'CSV' }).click()])
  expect(await readFile(await csv.path(), 'utf8')).toContain('직접시간')
})

test('백업을 받아 미리 보고 복원한다', async ({ page }) => {
  await page.goto('/settings')
  const [file] = await Promise.all([page.waitForEvent('download'), page.getByRole('link', { name: '백업 받기' }).click()])
  const path = await file.path()
  await call(page.request, 'POST', '/projects', { title: '복원하면 사라질 것' })
  await page.getByLabel('백업 파일').setInputFiles({ name: 'b.json', mimeType: 'application/json', buffer: await readFile(path) })
  await expect(page.getByRole('dialog')).toContainText('지금 기록은 모두 지워지고')
  await pressed(page, '지금 기록을 지우고 복원').click()
  await expect(page.getByText('복원했습니다.')).toBeVisible()
  await page.goto('/projects')
  await expect(page.getByRole('link', { name: '문서 정리 도구' })).toBeVisible()
  await expect(page.getByText('복원하면 사라질 것')).toHaveCount(0)
})

test('실험을 끄면 진행할 수 없고 기록은 읽을 수 있다', async ({ page }) => {
  await page.goto('/settings')
  await pressed(page, '끄기').click()
  await page.goto('/projects?closed=1')
  await page.getByRole('link', { name: /줄바꿈을 확인한다/ }).click()
  await expect(page.getByText('모의 외주 실험이 꺼져 있습니다. 내용은 볼 수 있습니다.')).toBeVisible()
  await tab(page, '대화')
  await expect(page.getByLabel('메시지')).toHaveCount(0)
})

test('휴대폰에서 읽는 순서, 입력칸 크기, 가려짐을 확인한다', async ({ browser }) => {
  const page = await browser.newPage({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, storageState: 'test-results/login.json' })
  await page.goto('/?show=demo')
  await expect(page.getByRole('heading', { name: /확인할 일/ })).toBeVisible()
  const heads = await page.locator('.panel h2').evaluateAll((els) => els.map((e) => ({ text: e.textContent!, top: e.getBoundingClientRect().top })).filter((h) => /확인할 일|진행 중인|작업 시간/.test(h.text)))
  expect(heads.map((h) => h.text.replace(/ \d+$/, ''))).toEqual(['확인할 일', '진행 중인 프로젝트', '이번 주 작업 시간'])
  expect(heads.map((h) => h.top)).toEqual(heads.map((h) => h.top).sort((a, b) => a - b))
  await page.goto('/projects/new')
  const sizes = await page.locator('input:visible, textarea:visible').evaluateAll((els) => els.map((e) => parseFloat(getComputedStyle(e).fontSize)))
  expect(Math.min(...sizes)).toBeGreaterThanOrEqual(16)
  await page.goto('/settings')
  const last = page.getByRole('button', { name: '백업에서 복원' })
  await last.focus()
  await last.evaluate((e) => e.scrollIntoView({ block: 'nearest' }))
  const box = (await last.boundingBox())!
  expect(box.y + box.height).toBeLessThanOrEqual((await page.locator('.bottom').boundingBox())!.y)
  await page.close()
})

test('고정된 머리글이 포커스를 가리지 않는다', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 500 })
  const demo = (await call(page.request, 'GET', '/projects?show=demo')).find((r: { label: string; project_title: string }) => r.project_title.includes('성적서'))
  await page.goto(`/projects/${demo.project_id}?run=${demo.id}&tab=requirements`)
  const target = page.getByText('공통 양식 3종 유지')
  await page.evaluate(() => scrollTo(0, 9999))
  await target.evaluate((e) => e.scrollIntoView({ block: 'nearest' }))
  const head = (await page.locator('.runhead').boundingBox())!
  expect((await target.boundingBox())!.y).toBeGreaterThanOrEqual(head.y + head.height)
})

test('나란한 카드는 위아래 끝이 맞고 같은 문제는 한 번만 나온다', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  const demo = (await call(page.request, 'GET', '/projects?show=demo')).find((r: { project_title: string; label: string }) => r.project_title.includes('성적서') && r.label === '실행 2')
  const run = `/projects/${demo.project_id}?run=${demo.id}`
  for (const path of ['/?show=demo', '/analytics?show=demo', run, ...['requirements', 'develop', 'delivery', 'profit'].map((t) => `${run}&tab=${t}`)]) {
    await page.goto(path)
    await expect(page.locator('.cols2').first(), path).toBeVisible()
    const uneven = await page.locator('.cols2').evaluateAll((grids) => grids.flatMap((g) => {
      const rows = new Map<number, number[]>()
      for (const c of g.children) {
        const last = (c.matches('.panel') ? c : c.lastElementChild!).getBoundingClientRect()
        const top = Math.round(c.getBoundingClientRect().top)
        rows.set(top, [...(rows.get(top) ?? []), Math.round(last.bottom)])
      }
      return [...rows.values()].filter((b) => Math.max(...b) - Math.min(...b) > 1)
    }))
    expect(uneven, path).toEqual([])
  }
  await page.goto('/?show=demo')
  const list = page.locator('.panel', { has: page.getByRole('heading', { name: /확인할 일/ }) })
  await expect(list.getByRole('link', { name: /검증 실패/ })).toHaveCount(1)
  await expect(list.getByRole('link', { name: /검증 실패.*막힘.*밤 작업/ })).toHaveCount(1)
})
