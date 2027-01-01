import { expect, test, type Page } from '@playwright/test'

test('PC와 모바일에서 가상 작업을 서로 확인하고 입력 중인 문구를 유지한다', async ({ browser, page, request, baseURL }) => {
  const created = await request.post('/api/projects', { data: { title: '두 기기 시험', goal: '가상 작업 공유' } })
  expect(created.ok()).toBeTruthy()
  const path = `/projects/${(await created.json()).project_id}?tab=plan`
  const phone = await browser.newContext({
    storageState: { cookies: [], origins: [] },
    baseURL, viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true,
  })
  const save = async (p: Page, title: string) => {
    await p.getByRole('button', { name: '작업 추가' }).click()
    await p.getByLabel('작업', { exact: true }).fill(title)
    await p.getByRole('button', { name: '저장', exact: true }).click()
    await expect(p.getByRole('dialog')).toHaveCount(0)
  }
  try {
    expect((await phone.request.get('/api/session')).status()).toBe(401)
    await phone.request.get('/open?key=e2e')
    const mobile = await phone.newPage()
    await Promise.all([page.goto(path), mobile.goto(path)])
    await expect(mobile.getByRole('button', { name: '작업 추가' })).toBeVisible()
    await save(page, '가상 목차 작성')
    await expect(mobile.getByText('가상 목차 작성', { exact: true })).toBeVisible({ timeout: 18000 })
    await page.getByRole('button', { name: '작업 추가' }).click()
    const input = page.getByLabel('작업', { exact: true })
    await input.fill('작성 중인 작업')
    await save(mobile, '가상 목차 검토')
    await page.evaluate(() => window.dispatchEvent(new Event('online')))
    await expect(input).toHaveValue('작성 중인 작업')
    await page.keyboard.press('Escape')
    await expect(page.getByText('가상 목차 검토', { exact: true })).toBeVisible({ timeout: 18000 })
  } finally {
    await phone.close()
  }
})
