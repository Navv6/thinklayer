import { expect, test } from '@playwright/test'

// 실제 Tailscale 대신 브라우저가 시험용 주소를 이 컴퓨터로 찾아가게 한다. HTTPS와 프록시는 실기에서 확인한다.
const HOST = 'laptop.tail1234.ts.net'
test.use({ launchOptions: { args: [`--host-resolver-rules=MAP ${HOST} 127.0.0.1`] } })

test('PC에서 만든 번호로 휴대폰을 연결하고 예산을 본 뒤 끊는다', async ({ browser, page, baseURL }) => {
  const phone = await browser.newContext({ storageState: { cookies: [], origins: [] }, baseURL: baseURL!.replace('127.0.0.1', HOST), viewport: { width: 360, height: 780 }, isMobile: true, hasTouch: true })
  try {
    await page.request.patch('/api/settings', { data: { budget_krw: 150000, monthly_target_krw: 3000000 } })
    await page.goto('/')
    await expect(page.getByText('이번 달 0원 / 예산 150,000원')).toBeVisible()
    await expect(page.getByLabel('요약')).toContainText('월 매출 목표3,000,000원')

    const mobile = await phone.newPage()
    await mobile.goto('/')
    await mobile.getByLabel('연결 번호').fill('00000000')
    await mobile.getByRole('button', { name: '연결', exact: true }).click()
    await expect(mobile.getByRole('alert')).toContainText('번호가 다르거나 만료')

    await page.goto('/settings')
    await page.getByRole('button', { name: '번호 만들기' }).click()
    const code = await page.getByText(/^\d{4} \d{4}$/).innerText()
    await mobile.getByLabel('연결 번호').fill(code)
    await mobile.getByRole('button', { name: '연결', exact: true }).click()
    await expect(mobile.getByText('이번 달 0원 / 예산 150,000원')).toBeVisible()
    await expect(mobile.getByLabel('요약')).toContainText('월 매출 목표3,000,000원')
    expect(await mobile.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
    await mobile.goto('/settings')
    await expect(mobile.getByRole('heading', { name: '목표와 예산' })).toBeVisible()
    await expect(mobile.getByRole('button', { name: '번호 만들기' })).toHaveCount(0)

    await page.getByRole('button', { name: '모든 휴대폰 끊기' }).click()
    await mobile.goto('/')
    await expect(mobile.getByLabel('연결 번호')).toBeVisible()
  } finally {
    await phone.close()
  }
})
