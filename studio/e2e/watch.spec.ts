import { execFileSync } from 'node:child_process'
import { expect, test } from '@playwright/test'

// 홈에 새 알림을 만들므로 이름순으로 마지막에 온다
test('에이전트 실행을 자동으로 모으고 바꾼 화면을 전후로 비교한다', async ({ page, baseURL }) => {
  test.setTimeout(120_000)
  const made = await (await page.request.post('/api/projects', { data: { title: '가상 도서관 개발' } })).json()
  await page.setViewportSize({ width: 360, height: 780 })
  for (const [name, path] of [['before', '/projects'], ['after', '/settings']]) {
    await page.goto(path)
    await expect(page.locator('h1')).toBeVisible()
    await page.screenshot({ path: `test-results/${name}.png` })
  }
  execFileSync('uv', ['run', '--project', '../engine', 'python', 'e2e/seed_agents.py', new URL(baseURL!).port, 'test-results'], { stdio: 'inherit', env: { ...process.env, PYTHONUTF8: '1' } })

  const notice = page.locator('.notice').filter({ hasText: '가상 도서관 실행을 모으고 있습니다' })
  await expect(async () => { await page.goto('/'); await expect(notice).toBeVisible({ timeout: 1500 }) }).toPass({ timeout: 60_000 })
  // 연결할 프로젝트가 없으면 새로 만든다. 지우면 다시 안내한다
  await notice.getByRole('button', { name: '연결' }).click()
  await page.getByRole('dialog').getByRole('button', { name: '저장' }).click()
  await expect(notice).toHaveCount(0)
  const rows = await (await page.request.get('/api/projects')).json() as { project_id: number; project_title: string }[]
  await page.request.delete(`/api/projects/${rows.find((r) => r.project_title === '가상 도서관')!.project_id}`, { data: {} })
  await page.goto('/')
  await notice.getByRole('button', { name: '연결' }).click()
  await page.getByRole('dialog').getByLabel('Studio 프로젝트').selectOption({ label: '가상 도서관 개발' })
  await page.getByRole('dialog').getByRole('button', { name: '저장' }).click()
  await expect(notice).toHaveCount(0)
  await expect(page.getByLabel('요약')).toContainText('에이전트 실행0.5시간')

  const task = await page.request.post('/api/runs/' + made.run_id + '/tasks', { data: { title: '대출 확인', priority: 'high' } })
  expect(task.ok()).toBeTruthy()
  await page.goto('/projects/' + made.project_id + '?tab=project')
  await expect(page.getByText('계획 비공개')).toBeVisible()
  await page.getByRole('button', { name: '저장소와 공유 설정' }).click()
  const form = page.getByRole('dialog')
  await form.getByLabel('공개 GitHub 저장소').fill('https://invalid.test/repo')
  await form.getByRole('button', { name: '저장' }).click()
  await expect(form.getByRole('alert')).toBeVisible()
  await form.getByLabel('공개 GitHub 저장소').fill('')
  await form.getByLabel('이 프로젝트의 계획을 MCP에 공유').check()
  await form.getByRole('button', { name: '저장' }).click()
  await expect(page.getByText('계획 공유 중')).toBeVisible()

  for (const width of [360, 1440]) {
    await page.setViewportSize({ width, height: 900 })
    const fits = () => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)
    await page.goto('/projects/' + made.project_id + '?tab=project')
    await expect(page.getByText('우선순위 높음')).toBeVisible()
    await expect(page.getByText('결과 대조용 지문', { exact: false })).toBeVisible()
    await page.getByLabel('보고 날짜').fill('2000-01-01')
    await expect(page.getByText('해당 날짜에 진행한 실행이 없습니다.')).toBeVisible()
    expect(await fits()).toBe(true)
    await page.screenshot({ path: 'test-results/project-' + width + '.png', fullPage: true })
    await page.goto(`/projects/${made.project_id}?tab=develop`)
    await expect(page.getByText('대출 버튼을 찾기 쉽게 바꾸기')).toBeVisible()
    await expect(page.getByText('다음: 실제 휴대폰에서 확인')).toBeVisible()
    await expect(page.getByText('교차 검증 통과 · Codex · 버튼이 한 손에 닿음')).toBeVisible()
    await expect(page.getByText('Claude Code · claude-demo')).toContainText('작업 0.5시간')
    await expect(page.getByText('검증 남음', { exact: true })).toBeVisible()
    expect(await fits()).toBe(true)
    await page.screenshot({ path: `test-results/activity-${width}.png`, fullPage: true })

    await page.goto(`/projects/${made.project_id}?tab=screens`)
    for (const name of ['홈 바꾸기 전', '홈 바꾼 뒤']) {
      const shot = page.getByRole('img', { name })
      await expect(shot).toBeVisible()
      expect(await shot.evaluate((x: HTMLImageElement) => x.naturalWidth)).toBe(360)
    }
    expect(await fits()).toBe(true)
    await page.screenshot({ path: `test-results/screens-${width}.png`, fullPage: true })
    await page.getByRole('button', { name: '겹쳐 보기' }).click()
    await page.getByRole('slider').fill('30')
    await expect(page.getByText('바꾼 뒤 화면 30%')).toBeVisible()
    expect(await fits()).toBe(true)
  }
  await page.screenshot({ path: 'test-results/screens-over.png', fullPage: true })
})
