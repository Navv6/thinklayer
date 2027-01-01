import { mkdirSync, writeFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { expect, test } from '@playwright/test'

// 프로젝트를 만들므로 첫 프로젝트 번호를 쓰는 studio.spec.ts 뒤에 온다
test('문서와 데이터를 등록해 찾고 품질을 확인하고 외주 공유 범위를 바꾼다', async ({ page }) => {
  const docs = resolve('test-results/docs')
  mkdirSync(docs, { recursive: true })
  writeFileSync(`${docs}/port.md`, '# 포트 충돌\n번호를 15432로 바꾼다')
  writeFileSync(resolve('test-results/sales.csv'), '상품,수량\n연필,3\n연필,3\n지우개,\n')
  const before = (await (await page.request.get('/api/session')).json()).settings.simulation_enabled as boolean
  await page.request.patch('/api/settings', { data: { simulation_enabled: true } })
  const made = await (await page.request.post('/api/projects', { data: { title: '가상 견적 작업', kind: 'simulation', customer_mode: 'scenario', scenario_key: 'EXT-001' } })).json()

  await page.goto('/')
  await page.getByRole('navigation', { name: '주 메뉴' }).first().getByRole('link', { name: 'MCP' }).click()
  const form = page.getByRole('dialog')
  await page.getByRole('button', { name: '문서 폴더 등록' }).click()
  await form.getByLabel('이름').fill('개발 문서')
  await form.getByLabel('키', { exact: true }).fill('notes')
  await form.getByLabel('폴더 경로').fill('없는 폴더')
  await form.getByRole('button', { name: '저장' }).click()
  await expect(form.getByRole('alert')).toBeVisible()
  await form.getByLabel('폴더 경로').fill(docs)
  await form.getByRole('button', { name: '저장' }).click()
  await expect(page.getByText('개발 문서')).toBeVisible()
  await page.getByLabel('지식 검색어').fill('포트 충돌')
  await page.getByRole('button', { name: '찾기' }).click()
  await page.getByText('문서 · 포트 충돌').click()
  await expect(page.getByText('번호를 15432로 바꾼다')).toBeVisible()

  await page.getByRole('button', { name: '데이터 등록' }).click()
  await form.getByLabel('이름').fill('판매 기록')
  await form.getByLabel('키', { exact: true }).fill('sales')
  await form.getByLabel('파일 경로').fill(resolve('test-results/sales.csv'))
  await form.getByRole('button', { name: '저장' }).click()
  await page.getByRole('button', { name: '품질 확인' }).click()
  await expect(page.getByText('똑같은 행 1개')).toBeVisible()
  await expect(page.getByText('수량: 빈 값 1개')).toBeVisible()

  await page.getByRole('button', { name: '공유 범위' }).first().click()
  await form.getByLabel('외주 정보').selectOption('work')
  await form.getByRole('button', { name: '저장' }).click()
  await expect(page.getByText('금액 빼고 공유')).toBeVisible()
  await expect(page.getByText('모의 · 직접 0시간')).toBeVisible()

  for (const width of [360, 1440]) {
    await page.setViewportSize({ width, height: 900 })
    await expect(page.getByText('똑같은 행 1개')).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
    await page.screenshot({ path: `test-results/mcp-${width}.png`, fullPage: true })
  }
  for (const name of ['개발 문서', '판매 기록']) await page.getByRole('button', { name: `${name} 등록 해제` }).click()
  await expect(page.getByText('CSV, JSON, SQLite 파일이나 공개 API를 등록하면', { exact: false })).toBeVisible()
  await page.request.delete(`/api/projects/${made.project_id}`, { data: {} })
  await page.request.patch('/api/settings', { data: { simulation_enabled: before } })
})
