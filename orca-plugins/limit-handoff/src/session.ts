// 에이전트 세션 기록(JSONL)을 이어 읽는다. 에이전트마다 다른 형식은 agents.ts의 규칙이 해석한다.
import { closeSync, existsSync, openSync, readdirSync, readSync, statSync } from 'node:fs'
import { join } from 'node:path'

export type Session = {
  agent: string
  file: string
  offset: number
  id: string
  cwd: string
  /** Orca에서 사람이 연 대화만 true. 하위 에이전트는 부모가 결과를 처리한다. */
  byUser: boolean
  /** 첫 요청과 최근 요청. */
  requests: string[]
  answer: string
  /** 마지막 턴이 한도로 끝났다면 그 시각과 풀리는 시각(ms). 새 턴이 시작되면 지운다. */
  limit: { at: number; until: number } | null
  /** 마지막으로 정상 완료한 시각(ms). */
  succeededAt: number
}

export type Rule = {
  /** Orca의 에이전트 id. `orca agent launch --agent`에 그대로 쓴다. */
  id: string
  label: string
  /** 세션 기록이 쌓이는 폴더. */
  root: () => string
  /** 기록 한 줄을 세션에 반영한다. */
  apply: (s: Session, row: any) => void
}

export const clip = (text: string, max: number) => (text.length > max ? `${text.slice(0, max)}…` : text)

const KEEP_REQUESTS = 5
/** 목표가 담긴 첫 요청은 항상 남긴다. */
export const keepRequests = (list: string[]) =>
  list.length > KEEP_REQUESTS ? [list[0], ...list.slice(1 - KEEP_REQUESTS)] : list

export function asked(s: Session, text: string): void {
  s.limit = null
  s.requests = keepRequests([...s.requests, clip(text.trim(), 3000)])
}

export function finished(s: Session, at: number, answer?: unknown): void {
  s.limit = null
  s.succeededAt = at
  if (answer) s.answer = clip(String(answer), 2000)
}

const FALLBACK_MS = 5 * 60 * 60_000

/** "try again at 3:37 PM", "resets Jan 5, 1am"에서 풀리는 시각을 읽는다. 못 읽으면 다섯 시간 뒤로 본다. */
export function resetTime(message: string, at: number): number {
  const m =
    /(?:again at|resets?(?: at)?)\s+(?:([A-Z][a-z]{2})[a-z]*\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(?:\d{4},?\s+)?(?:at\s+)?)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)/i.exec(message)
  if (!m) return at + FALLBACK_MS
  const t = new Date(at)
  if (m[1]) {
    const month = 'janfebmaraprmayjunjulaugsepoctnovdec'.indexOf(m[1].toLowerCase()) / 3
    if (!Number.isInteger(month) || month < 0) return at + FALLBACK_MS
    t.setMonth(month, Number(m[2]))
  }
  t.setHours((Number(m[3]) % 12) + (m[5].toLowerCase() === 'pm' ? 12 : 0), Number(m[4] ?? 0), 0, 0)
  if (t.getTime() <= at) {
    if (m[1]) t.setFullYear(t.getFullYear() + 1)
    else t.setDate(t.getDate() + 1)
  }
  return t.getTime()
}

/** 지난번 이후 추가된 온전한 줄만 읽는다. 쓰는 중인 마지막 줄은 다음에 읽는다. */
function readNew(s: Session, rule: Rule): void {
  const size = statSync(s.file).size
  if (size <= s.offset) return
  const buffer = Buffer.alloc(size - s.offset)
  const fd = openSync(s.file, 'r')
  let length = 0
  try {
    length = readSync(fd, buffer, 0, buffer.length, s.offset)
  } finally {
    closeSync(fd)
  }
  let start = 0
  for (let end = buffer.indexOf(10); end !== -1 && end < length; end = buffer.indexOf(10, start)) {
    let row: any = null
    try {
      row = JSON.parse(buffer.toString('utf8', start, end))
    } catch {
      // 깨진 줄은 건너뛴다.
    }
    if (row && typeof row === 'object') rule.apply(s, row)
    start = end + 1
  }
  s.offset += start
}

/** `since` 이후 바뀐 세션을 갱신하고 지금까지 읽은 세션을 모두 돌려준다. */
export function scanSessions(rule: Rule, since: number, known: Map<string, Session>): Session[] {
  const root = rule.root()
  if (existsSync(root)) {
    for (const name of readdirSync(root, { recursive: true }) as string[]) {
      if (!name.endsWith('.jsonl')) continue
      const file = join(root, name)
      try {
        let s = known.get(file)
        if (!s) {
          if (statSync(file).mtimeMs < since) continue
          s = { agent: rule.id, file, offset: 0, id: '', cwd: '', byUser: false, requests: [], answer: '', limit: null, succeededAt: 0 }
          known.set(file, s)
        }
        readNew(s, rule)
      } catch {
        // 옮겨지거나 잠긴 파일은 다음 확인에서 다시 읽는다.
      }
    }
  }
  return [...known.values()].filter((s) => s.agent === rule.id)
}
