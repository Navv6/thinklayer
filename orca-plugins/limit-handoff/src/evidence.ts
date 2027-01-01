// 파일을 바꾼 세션이 ThinkLayer에 근거를 남겼는지 확인하고, 없으면 그 에이전트에게 한 번 요청한다.
import { execFile } from 'node:child_process'
import { readFileSync, statSync } from 'node:fs'
import { join } from 'node:path'
import type { OrcaWorkerApi } from 'orca/worker'
import { labelOf } from './agents'
import { launcher } from './launch'
import { EVIDENCE, type Session } from './session'
import { findWorkspace, normal } from './worker'

/** 사람이 이끄는 대화는 답을 읽거나 이어서 말할 시간을 준다. 인계받은 세션은 바로 확인한다. */
const IDLE_MS = 10 * 60_000
/** Orca가 기록한 종료 시각과 세션 기록의 차이는 실측 0.02초 이내다. */
const SAME_TURN_MS = 3_000
const KEEP_MS = 7 * 24 * 60 * 60_000

type Mark = { at: number; asked: boolean; unproven: boolean }

/** 저장소가 기록을 요구할 때만 확인한다. ThinkLayer를 쓰지 않는 저장소는 건드리지 않는다. */
function required(path: string): boolean {
  return ['AGENTS.md', 'CLAUDE.md'].some((name) => {
    try {
      return readFileSync(join(path, name), 'utf8').includes('finish_run')
    } catch {
      return false
    }
  })
}

const git = (cwd: string, ...args: string[]): Promise<string> =>
  new Promise((resolve) => {
    execFile('git', ['--no-optional-locks', '-C', cwd, ...args], { timeout: 20_000, windowsHide: true, encoding: 'utf8', maxBuffer: 20_000_000 }, (error, out) => resolve(error ? '' : out))
  })

/** 셸 명령으로 바꾼 파일은 세션 기록에 드러나지 않아 Git과 수정 시각으로 찾는다. 시험에서는 바꿔 끼운다. */
export const files = {
  async changedBetween(path: string, from: number, to: number): Promise<boolean> {
    const during = (at: number) => at >= from && at <= to + 1_000
    if (during(Number((await git(path, 'log', '-1', '--format=%ct')).trim()) * 1000)) return true
    const names = (await git(path, 'status', '--porcelain', '-z', '--no-renames', '--untracked-files=all')).split('\0').filter(Boolean)
    return names.some((line) => {
      try {
        return during(statSync(join(path, line.slice(3))).mtimeMs)
      } catch {
        return false // 지운 파일
      }
    })
  }
}

const REQUEST = [
  `${EVIDENCE} 파일을 바꿨지만 ThinkLayer에 끝낸 실행이 없다. 사람이 없어도 판단을 따라갈 수 있게 지금 기록을 남겨.`,
  '- 진행 중인 실행이 있으면 그것을, 없으면 start_run으로 시작해.',
  '- 바꾼 이유, 겪은 실패와 재현 명령, 실제로 실행한 검증만 적어. 하지 않은 검증은 하지 않았다고 써.',
  '- finish_run으로 끝내고 다음 할 일을 남겨. 코드와 문서는 더 바꾸지 마.'
].join('\n')

export function createEvidence(orca: OrcaWorkerApi, notify: (title: string, body: string) => Promise<unknown>) {
  const looked = new Map<string, { turn: number; changed: boolean }>()
  const open = (s: Session, from: number) => s.byUser && s.id && !s.limit && s.succeededAt >= Math.max(from, s.askedAt) && (s.run?.at ?? 0) < s.askedAt

  return {
    pending: (sessions: Session[], from: number) => sessions.some((s) => open(s, from)),

    /** 근거 없이 끝난 세션의 수를 돌려준다. */
    async check(sessions: Session[], workspaces: Parameters<typeof findWorkspace>[0], from: number, now: number): Promise<number> {
      if ((await orca.settings.get('evidence')) === false) return 0
      const marks = ((await orca.storage.get('evidence')) ?? {}) as Record<string, Mark>
      const before = JSON.stringify(marks)
      for (const [id, mark] of Object.entries(marks)) {
        const s = sessions.find((x) => x.id === id)
        if (now - mark.at > KEEP_MS || (s?.run && s.run.at > mark.at)) delete marks[id]
      }
      for (const s of sessions) {
        if (!open(s, from)) continue
        const mark = marks[s.id]
        if (mark?.unproven) continue
        const workspace = findWorkspace(workspaces, s.cwd)
        if (!workspace || !required(workspace.path)) continue
        if (mark?.asked) {
          if (s.askedAt <= mark.at) continue // 요청이 아직 전달되지 않았다
          mark.unproven = true
          await notify('근거 없는 작업', `${labelOf(s.agent)}가 요청을 받고도 기록을 남기지 않았다. 바뀐 내용을 직접 확인해야 한다.`)
          continue
        }
        const handed = s.requests.some((text) => text.startsWith('[자동 인계 '))
        if (!handed && now - s.succeededAt < IDLE_MS) continue
        let seen = looked.get(s.id)
        if (seen?.turn !== s.succeededAt) {
          const changed = s.changedAt >= s.askedAt || (await files.changedBetween(workspace.path, s.askedAt, s.succeededAt))
          looked.set(s.id, (seen = { turn: s.succeededAt, changed }))
        }
        if (!seen.changed) continue

        // 보낸 뒤 응답을 잃어도 두 번 요청하지 않도록 먼저 기록한다.
        marks[s.id] = { at: now, asked: true, unproven: false }
        await orca.storage.set('evidence', marks)
        try {
          const same = (await launcher.chats()).filter((c) => c.agent === s.agent && normal(c.path) === normal(workspace.path) && c.state === 'done' && Math.abs(c.endedAt - s.succeededAt) < SAME_TURN_MS)
          if (same.length !== 1) throw new Error(`대화를 찾지 못함 (${same.length})`)
          await launcher.tell(same[0].orcaId, REQUEST)
          orca.log(`asked ${s.agent} ${s.id} for evidence`)
        } catch (error) {
          marks[s.id].unproven = true
          orca.log(`evidence request failed ${s.agent} ${s.id}: ${error instanceof Error ? error.message : error}`)
          await notify('근거 없는 작업', `${labelOf(s.agent)}가 파일을 바꾸고 기록하지 않았는데 요청을 보내지 못했다. 직접 확인해야 한다.`)
        }
      }
      if (JSON.stringify(marks) !== before) await orca.storage.set('evidence', marks)
      return Object.values(marks).filter((m) => m.unproven).length
    }
  }
}
