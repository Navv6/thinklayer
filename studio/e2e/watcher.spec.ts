import { expect, test } from '@playwright/test'

// 점검하면 이 컴퓨터에 설치된 MCP에 따라 홈 알림이 생길 수 있어 watch.spec.ts 뒤에 온다
test('상태 화면에서 DB와 수집을 보고 MCP 서버를 점검한다', async ({ page }) => {
  await page.goto('/')
  await expect(page.locator('h1')).toBeVisible()
  await expect(page.getByRole('link', { name: '상태 보기' })).toHaveCount(0)
  await page.getByRole('navigation', { name: '주 메뉴' }).first().getByRole('link', { name: '상태' }).click()
  await expect(page.getByRole('heading', { name: '문제 없음' })).toBeVisible()
  await expect(page.getByText('모두 적용')).toBeVisible()
  await expect(page.getByText('마지막 수집', { exact: false })).toBeVisible({ timeout: 15_000 })
  await page.getByRole('button', { name: '점검' }).click()
  await expect(page.getByText('점검을 마쳤습니다.')).toBeVisible({ timeout: 40_000 })
  for (const width of [360, 1440]) {
    await page.setViewportSize({ width, height: 900 })
    await expect(page.getByRole('heading', { name: '로그 수집' })).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
    await page.screenshot({ path: `test-results/status-${width}.png`, fullPage: true })
  }
})
