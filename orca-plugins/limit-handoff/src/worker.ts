// 에이전트가 사용 한도로 멈추면 같은 작업 공간에서 다음 에이전트를 시작한다.
import { existsSync } from 'node:fs'
import type { OrcaWorkerApi } from 'orca/worker'
import { labelOf, rules } from './agents'
import { buildPrompt, makeBrief, type Brief } from './brief'
import { createEvidence } from './evidence'
import { launcher, NotStarted } from './launch'
import { clip, scanSessions, type Session } from './session'

const EVERY_MS = 15_000
/** 이보다 오래된 한도 오류는 인계하지 않는다. 다른 에이전트를 기다리는 시간도 포함한다. 반복 실패에는 쓰지 않는다. */
const MAX_AGE_MS = 2 * 60 * 60_000
/** 방금 시작한 에이전트가 목록에 나타날 때까지 같은 작업 공간에서 더 시작하지 않는다. */
const SETTLE_MS = 60_000
const DAY_MS = 24 * 60 * 60_000
const KEEP_MS = 7 * DAY_MS
/** 잘못된 한도 감지로 인계가 끝없이 이어지는 것을 막는 작업 공간별 하루 상한. 반복 실패는 에이전트마다 한 번만 넘기므로 세지 않는다. */
const MAX_PER_DAY = 12

type Workspace = { id: string; path: string; hostId: string | null }
type Launch = { workspace: string; at: number; failed?: boolean }

export const normal = (path: string) => path.replace(/\\/g, '/').replace(/\/+$/, '').toLowerCase()
const message = (error: unknown) => (error instanceof Error ? error.message : String(error))

/** 세션 폴더를 담은 이 컴퓨터의 작업 공간 중 가장 안쪽 것. */
export function findWorkspace(list: Workspace[], cwd: string): Workspace | undefined {
  const at = normal(cwd)
  return list
    .filter((w) => w.hostId === null || w.hostId === 'local')
    .filter((w) => at === normal(w.path) || at.startsWith(`${normal(w.path)}/`))
    .sort((a, b) => normal(b.path).length - normal(a.path).length)[0]
}

/** 한도에 걸린 뒤 아직 풀리지 않았고, 그 뒤로 정상 작업한 세션도 없는 에이전트. */
export function limitedAgents(sessions: Session[], now: number): Set<string> {
  const limited = new Set<string>()
  for (const s of sessions) {
    if (!s.limit || s.limit.until <= now) continue
    const at = s.limit.at
    if (!sessions.some((o) => o.agent === s.agent && o.succeededAt > at)) limited.add(s.agent)
  }
  return limited
}

/** 같은 실패가 반복돼 막힘으로 끝낸 뒤 새 요청을 받지 않은 세션. */
const repeated = (s: Session) => s.run !== null && s.run.status === 'blocked' && s.run.repeated && s.askedAt <= s.run.at && s.succeededAt >= s.run.at

const parseOrder = (value: unknown) => [
  ...new Set(String(value ?? '').split(',').map((id) => id.trim().toLowerCase()).filter((id) => /^[a-z0-9-]+$/.test(id)))
]

let stop = () => {}

export default async function activate(orca: OrcaWorkerApi) {
  const known = new Map<string, Session>()
  const noticed = new Set<string>()

  // 처음 켠 시점 이전의 오류는 인계하지 않는다.
  let since = Number((await orca.storage.get('since')) ?? 0)
  const startFromNow = async () => {
    since = Date.now()
    await orca.storage.set('since', since)
  }
  if (!since) await startFromNow()
  let wasEnabled = true

  const notify = (title: string, body: string) =>
    orca.host.call('notifications.show', { title, body }).catch(() => undefined)
  const notifyOnce = async (key: string, title: string, body: string) => {
    if (noticed.has(key)) return
    noticed.add(key)
    await notify(title, body)
  }
  const show = (text: string, tone: 'neutral' | 'accent' | 'warning', tooltip: string) =>
    orca.host.call('statusBar.update', { id: 'state', text, tone, tooltip: tooltip.slice(0, 256) }).catch(() => undefined)

  const evidence = createEvidence(orca, notify)

  async function scan(): Promise<string> {
    if ((await orca.settings.get('enabled')) === false) {
      wasEnabled = false
      await show('자동 인계 꺼짐', 'neutral', '플러그인 설정에서 켤 수 있다')
      return '꺼짐'
    }
    if (!wasEnabled) {
      wasEnabled = true
      await startFromNow()
    }

    const watched = rules.filter((rule) => existsSync(rule.root()))
    if (!watched.length) {
      const where = rules.map((rule) => rule.root()).join(', ')
      await show('자동 인계 불가', 'warning', `세션 폴더가 없다: ${where}`)
      return `세션 폴더가 없음: ${where}`
    }

    const now = Date.now()
    const from = Math.max(since, now - MAX_AGE_MS)
    const order = parseOrder((await orca.settings.get('agents')) ?? 'claude, codex')
    const handled = ((await orca.storage.get('handled')) ?? {}) as Record<string, number>
    const briefs = ((await orca.storage.get('briefs')) ?? {}) as Record<string, Brief>
    let launches = (((await orca.storage.get('launches')) ?? []) as Launch[]).filter((l) => now - l.at < DAY_MS)
    const count = { started: 0, waiting: 0, failed: 0 }

    // 상대가 한도 상태인지 알아야 하므로 인계 대상보다 넓게 읽는다.
    const sessions = watched.flatMap((rule) => scanSessions(rule, now - KEEP_MS, known))
    const limited = limitedAgents(sessions, now)
    /** 넘겨야 하는 시각. 한도에 걸렸거나, 같은 실패가 반복돼 막힘으로 끝낸 경우다. */
    const stoppedAt = (s: Session) => s.limit?.at ?? (repeated(s) ? s.run!.at : 0)
    const stuck = sessions
      .filter((s) => s.byUser && s.id && s.requests.length && stoppedAt(s) >= (s.limit ? from : Math.max(since, now - KEEP_MS)))
      // 인계한 뒤 다시 정상으로 일했다면 다음 한도는 새 인계다.
      .filter((s) => !handled[s.id] || (s.limit ? s.succeededAt : s.run!.at) > handled[s.id])
      .sort((a, b) => stoppedAt(a) - stoppedAt(b))

    const workspaces = stuck.length || evidence.pending(sessions, from) ? (await orca.host.call('workspace.list', {})).workspaces : []
    for (const s of stuck) {
      const workspace = findWorkspace(workspaces, s.cwd)
      if (!workspace) continue // Orca 밖에서 실행한 세션
      const name = labelOf(s.agent)
      const failed = s.limit ? null : s.run!
      const brief = makeBrief(s, briefs, now)

      // 반복 실패는 같은 실패로 막힌 적이 없는 에이전트에게만 넘긴다. 한도로 넘긴 에이전트는 다시 맡을 수 있다.
      const fresh = order.filter((id) => id !== s.agent && !(failed && brief.chain.some((c) => c.failed && c.agent === id)))
      if (!fresh.length && failed) {
        handled[s.id] = now
        await orca.storage.set('handled', handled)
        await notify('사람의 결정 필요', `모든 에이전트가 같은 곳에서 막혔다. ${clip(failed.next, 300)}`)
        continue
      }
      const targets = fresh.filter((id) => !limited.has(id))
      if (!targets.length) {
        count.waiting++
        await notifyOnce(`${s.id}:all`, failed ? `${name} 반복 실패` : `${name} 한도 도달`, `이어받을 에이전트가 모두 한도에 걸렸다. ${failed ? '' : '두 시간 안에 '}풀리면 자동으로 넘긴다.`)
        continue
      }
      const { agents } = await orca.host.call('agents.list', { workspaceId: workspace.id })
      const recent = launches.filter((l) => l.workspace === workspace.id)
      if (agents.some((a) => a.state !== 'done' && a.sessionId !== s.id) || recent.some((l) => now - l.at < SETTLE_MS)) {
        count.waiting++
        await notifyOnce(`${s.id}:busy`, failed ? `${name} 반복 실패` : `${name} 한도 도달`, '같은 작업 공간의 다른 에이전트가 끝나면 자동으로 넘긴다.')
        continue
      }
      if (s.limit && recent.filter((l) => !l.failed).length >= MAX_PER_DAY) {
        count.failed++
        await notifyOnce(`${s.id}:cap`, '자동 인계 중단', `이 작업 공간에서 하루 ${MAX_PER_DAY}번 넘겼다. 직접 확인해야 한다.`)
        continue
      }

      // 시작 응답을 잃어도 두 번 실행하지 않도록 먼저 기록한다.
      const key = `${now.toString(36)}${Math.random().toString(36).slice(2, 6)}`
      briefs[key] = brief
      handled[s.id] = now
      launches = [...launches, { workspace: workspace.id, at: now, failed: !!failed }]
      for (const [id, at] of Object.entries(handled)) if (now - at > KEEP_MS) delete handled[id]
      for (const [id, brief] of Object.entries(briefs)) if (now - brief.at > KEEP_MS) delete briefs[id]
      await orca.storage.set('briefs', briefs)
      await orca.storage.set('launches', launches)
      await orca.storage.set('handled', handled)

      const prompt = buildPrompt(key, brief, s.answer, failed ?? undefined)
      let reason = ''
      for (const target of targets) {
        try {
          const kind = await launcher.start(target, workspace.id, prompt)
          count.started++
          reason = ''
          orca.log(`handed off ${s.agent} ${s.id} -> ${target} (${kind})`)
          await notify(
            `${labelOf(target)}가 이어받음`,
            kind === 'terminal'
              ? '터미널로 열렸다. 첫 실행 안내나 확인 화면에서 멈춰 있지 않은지 봐야 한다.'
              : `${name}가 ${failed ? '같은 실패를 반복해' : '사용 한도에 도달해'} 같은 작업 공간에서 작업을 넘겼다.`
          )
          break
        } catch (error) {
          reason = message(error)
          orca.log(`launch failed ${s.agent} ${s.id} -> ${target}: ${reason}`)
          if (!(error instanceof NotStarted)) break
        }
      }
      if (reason) {
        count.failed++
        await notify('자동 인계 실패', '중복 실행을 막기 위해 다시 시도하지 않는다. Hand Off to Agent로 직접 넘겨야 한다.')
      }
    }

    const unproven = await evidence.check(sessions, workspaces, from, now)

    const names = [...limited].map(labelOf).join(', ')
    if (count.failed) await show('인계 실패', 'warning', 'Hand Off to Agent로 직접 넘겨야 한다')
    else if (count.waiting) await show(`인계 대기 ${count.waiting}`, 'warning', names ? `한도 상태: ${names}` : '다른 에이전트가 끝나기를 기다린다')
    else if (unproven) await show(`근거 없음 ${unproven}`, 'warning', '파일을 바꾸고 ThinkLayer에 기록하지 않은 대화가 있다. 바뀐 내용을 직접 확인해야 한다')
    else await show('자동 인계 켜짐', 'accent', `감시 중: ${watched.map((r) => r.label).join(', ')}${names ? ` · 한도 상태: ${names}` : ''}`)
    return `인계 ${count.started}, 대기 ${count.waiting}, 실패 ${count.failed}`
  }

  // 겹쳐 실행하면 같은 세션을 두 번 넘길 수 있어 한 줄로 세운다.
  let queue: Promise<unknown> = Promise.resolve()
  const run = (): Promise<string> => {
    const next = queue.then(scan)
    queue = next.catch((error) => orca.log(`scan failed: ${message(error)}`))
    return next
  }

  orca.commands.register('scan', run)
  const timer = setInterval(() => void run().catch(() => undefined), EVERY_MS)
  stop = () => clearInterval(timer)
}

export function deactivate() {
  stop()
}
