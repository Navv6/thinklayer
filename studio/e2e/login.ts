import { request, type FullConfig } from '@playwright/test'

export default async function login(config: FullConfig) {
  const r = await request.newContext({ baseURL: config.projects[0].use.baseURL })
  await r.get('/open?key=e2e')
  await r.storageState({ path: 'test-results/login.json' })
}
