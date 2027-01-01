// 에이전트를 Orca 채팅으로 시작한다. 플러그인 API의 agent.launch는 터미널만 열 수 있는데,
// 터미널 에이전트는 첫 실행 안내나 폴더 신뢰 확인에서 사람을 기다리며 멈출 수 있다.
import { execFile } from 'node:child_process'
import { existsSync } from 'node:fs'
import { dirname, isAbsolute, join } from 'node:path'

/** 시작되지 않은 것이 확실한 실패. 이때만 다음 에이전트를 시도해도 중복 실행되지 않는다. */
export class NotStarted extends Error {}
const NOT_STARTED = /not_found|not_installed|unsupported|not_supported|unknown_agent|invalid_argument|disabled/

function findCli(): string {
  const name = process.platform === 'win32' ? 'orca.exe' : 'orca'
  const found = [
    process.env.ORCA_CLI_COMMAND,
    join(dirname(process.execPath), 'resources', 'bin', name),
    process.env.LOCALAPPDATA && join(process.env.LOCALAPPDATA, 'Programs', 'Orca', 'resources', 'bin', name)
  ].find((path) => path && isAbsolute(path) && /orca(\.exe)?$/i.test(path) && existsSync(path))
  if (!found) throw new Error('Orca CLI를 찾지 못함')
  return found
}

/** workspace.list의 id는 `identity:…`나 `folder:…`처럼 이미 CLI 선택자다. 접두어가 없는 id만 감싼다. */
export const selector = (workspaceId: string) =>
  /^(identity|folder|id):/.test(workspaceId) ? workspaceId : `id:${workspaceId}`

/** 셸을 거치지 않으므로 요청 문장이 명령으로 해석되지 않는다. */
const cli = (args: string[]): Promise<any> =>
  new Promise((resolve, reject) => {
    execFile(findCli(), [...args, '--json'], { timeout: 60_000, windowsHide: true, encoding: 'utf8', maxBuffer: 20_000_000 }, (_, stdout) => {
      try {
        const reply = JSON.parse(stdout)
        if (reply.ok) resolve(reply.result ?? {})
        else reject(new Error(String(reply.error?.code ?? 'failed')))
      } catch {
        reject(new Error(`orca ${args[0]} ${args[1]} 실패`))
      }
    })
  })

export type Chat = { orcaId: string; agent: string; path: string; state: string; endedAt: number }

/** 시작된 방식을 돌려준다. 시험에서는 `launcher.start`를 바꿔 끼운다. */
export const launcher = {
  chats: async (): Promise<Chat[]> =>
    ((await cli(['worktree', 'ps'])).worktrees ?? []).flatMap((w: any) =>
      (w.agents ?? []).filter((a: any) => a.orcaSessionId).map((a: any) => ({
        orcaId: a.orcaSessionId, agent: a.agentType, path: w.path, state: a.state, endedAt: a.mainAgent?.stateStartedAt ?? 0
      }))),
  tell: async (orcaId: string, text: string): Promise<void> => void (await cli(['agent', 'send', `orca_session_id:${orcaId}`, text])),
  start: (agent: string, workspaceId: string, prompt: string): Promise<string> =>
    new Promise((resolve, reject) => {
      const args = ['agent', 'launch', '--agent', agent, '--surface', 'chat', '--worktree', selector(workspaceId), '--prompt', prompt, '--json']
      // 셸을 거치지 않으므로 요청 문장이 명령으로 해석되지 않는다.
      execFile(findCli(), args, { timeout: 60_000, windowsHide: true, encoding: 'utf8' }, (error, stdout) => {
        try {
          const reply = JSON.parse(stdout)
          if (reply.ok) {
            const result = reply.result ?? {}
            return resolve(String((result.outcome ?? result.launch?.outcome)?.kind ?? 'unknown'))
          }
          const code = String(reply.error?.code ?? 'launch_failed')
          reject(NOT_STARTED.test(code) ? new NotStarted(code) : new Error(code))
        } catch {
          // execFile의 오류 문구에는 프롬프트 전체가 들어 있어 기록하지 않는다.
          reject(new Error(`orca agent launch 실패 (${(error as { code?: unknown } | null)?.code ?? 'no_reply'})`))
        }
      })
    })
}
