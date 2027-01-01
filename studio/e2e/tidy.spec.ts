import { expect, test } from '@playwright/test'

// studio.spec.ts는 첫 프로젝트 번호가 1이라고 가정하므로 이 파일은 이름순으로 그 뒤에 온다
test('프로젝트를 고치고 목록과 상세 화면에서 삭제한다', async ({ page }) => {
  for (const title of ['목록에서 지울 것', '상세에서 지울 것']) await page.request.post('/api/projects', { data: { title } })
  await page.goto('/projects')
  const row = (name: string) => page.getByRole('row').filter({ hasText: name })
  await row('목록에서 지울 것').getByRole('button', { name: '수정' }).click()
  await page.getByRole('dialog').getByLabel('이름').fill('고친 이름')
  await page.getByRole('dialog').getByRole('button', { name: '저장' }).click()
  await expect(row('고친 이름')).toBeVisible()

  const ask = page.getByRole('dialog', { name: '프로젝트를 삭제할까요?' })
  await row('고친 이름').getByRole('button', { name: '삭제' }).click()
  await expect(ask).toContainText('고친 이름에 딸린 실행 1건')
  await ask.getByRole('button', { name: '취소' }).click()
  await expect(row('고친 이름')).toBeVisible()
  await row('고친 이름').getByRole('button', { name: '삭제' }).click()
  await ask.getByRole('button', { name: '삭제' }).click()
  await expect(row('고친 이름')).toHaveCount(0)

  await page.setViewportSize({ width: 360, height: 780 })
  await expect(row('상세에서 지울 것').getByRole('button', { name: '삭제' })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  await page.screenshot({ path: 'test-results/projects-phone.png' })
  await page.getByRole('link', { name: '상세에서 지울 것' }).click()
  await expect(page.getByRole('heading', { name: '상세에서 지울 것' })).toBeVisible()
  await page.locator('.runhead').getByRole('button', { name: '삭제' }).click()
  await ask.getByRole('button', { name: '삭제' }).click()
  await expect(page).toHaveURL(/\/projects$/)
  await expect(page.getByRole('heading', { name: '프로젝트', exact: true })).toBeVisible()
  await expect(row('상세에서 지울 것')).toHaveCount(0)
})
