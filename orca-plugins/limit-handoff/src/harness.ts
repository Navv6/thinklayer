// 임시 세션 폴더와 가짜 Orca로 플러그인을 띄운다. 실제 에이전트는 시작하지 않는다.
import { appendFileSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { mockHost, mountWorker } from 'orca/testing'
import { rules } from './agents'
import { files } from './evidence'
import { launcher, type Chat } from './launch'
import * as main from './worker'

const CAPABILITIES = ['workspace:read', 'agent:read', 'agent:launch', 'notifications:show', 'storage:own', 'settings:own']
const WORKSPACE = { id: 'w1', kind: 'worktree', name: 'demo', path: 'C:/work/demo', branch: 'main', hostId: 'local' }

export async function setup(options: { storage?: any; settings?: any; fail?: (agent: string) => Error | undefined; guide?: string } = {}) {
  const home = mkdtempSync(join(tmpdir(), 'limit-handoff-'))
  process.env.CODEX_HOME = join(home, 'codex')
  process.env.CLAUDE_CONFIG_DIR = join(home, 'claude')
  const path = (agent: string, name: string) => join(rules.find((r) => r.id === agent)!.root(), 'x', `${name}.jsonl`)
  for (const rule of rules) mkdirSync(join(rule.root(), 'x'), { recursive: true })
  const launches: { agent: string; workspaceId: string; prompt: string }[] = []
  launcher.start = async (agent, workspaceId, prompt) => {
    launches.push({ agent, workspaceId, prompt })
    const error = options.fail?.(agent)
    if (error) throw error
    return 'structured'
  }
  const demo = join(home, 'demo')
  mkdirSync(demo)
  writeFileSync(join(demo, 'AGENTS.md'), options.guide ?? '끝낼 때 finish_run을 부른다')
  const chats: Chat[] = []
  const told: { orcaId: string; text: string }[] = []
  const shell = { changed: false }
  launcher.chats = async () => chats
  launcher.tell = async (orcaId, text) => void told.push({ orcaId, text })
  files.changedBetween = async () => shell.changed
  const host = mockHost({
    capabilities: CAPABILITIES,
    storage: options.storage ?? { since: Date.now() - 60_000 },
    settings: { enabled: true, agents: 'claude, codex', ...options.settings },
    results: { 'workspace.list': { workspaces: [WORKSPACE, { ...WORKSPACE, id: 'w2', path: demo }], truncated: false }, 'agents.list': { agents: [] } }
  })
  const worker = await mountWorker(main, { host })
  return {
    host, worker, home, launches, demo, chats, told, shell,
    write: (agent: string, name: string, text: string) => writeFileSync(path(agent, name), text),
    append: (agent: string, name: string, text: string) => appendFileSync(path(agent, name), text),
    scan: () => worker.command('scan'),
    notices: () => host.callsOf('notifications.show').length,
    async end() {
      await worker.deactivate()
      rmSync(home, { recursive: true, force: true })
    }
  }
}
