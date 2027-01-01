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
  /** 마지막 요청을 받은 시각(ms). */
  askedAt: number
  /** 편집 도구로 마지막에 파일을 바꾼 시각(ms). */
  changedAt: number
  /** ThinkLayer가 같은 실패의 반복으로 넘기라고 답한 실행. 실행 번호 없이 기록한 실패는 프로젝트로 구분한다. */
  repeatedIn: Set<string>
  /** 마지막으로 끝낸 ThinkLayer 실행. */
  run: { at: number; status: string; summary: string; next: string; repeated: boolean } | null
  /** 결과를 기다리는 ThinkLayer 도구 호출. */
  calls: Map<string, { tool: string; input: any }>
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

/** 플러그인이 보낸 기록 요청. 사용자의 요청으로 세지 않는다. */
export const EVIDENCE = '[근거 기록 요청]'

export function asked(s: Session, text: string, at = Date.now()): void {
  s.limit = null
  s.askedAt = at
  if (text.trim().startsWith(EVIDENCE)) return
  s.requests = keepRequests([...s.requests, clip(text.trim(), 3000)])
}

export function finished(s: Session, at: number, answer?: unknown): void {
  s.limit = null
  s.succeededAt = at
  if (answer) s.answer = clip(String(answer), 2000)
}

/** ThinkLayer 도구의 결과는 에이전트마다 다른 깊이로 감싸여 있다. 안쪽 객체를 찾는다. */
function unwrap(value: unknown, depth = 0): any {
  if (depth > 6 || value == null) return {}
  if (typeof value === 'string') {
    try {
      return unwrap(JSON.parse(value), depth + 1)
    } catch {
      return {}
    }
  }
  if (Array.isArray(value)) return unwrap(value[0], depth + 1)
  const v = value as any
  if ('id' in v) return v
  return unwrap(v.result ?? v.structuredContent ?? v.text ?? v.content, depth + 1)
}

/** 성공한 ThinkLayer 도구 호출. */
export function recorded(s: Session, tool: string, input: any, result: unknown, at: number): void {
  if (tool === 'record_event') {
    if (unwrap(result).hand_off === true) s.repeatedIn.add(input?.run_id == null ? `project:${input?.project}` : String(input.run_id))
  } else if (tool === 'finish_run') {
    const repeated = [String(input?.run_id), `project:${input?.project}`].filter((key) => s.repeatedIn.delete(key)).length > 0
    s.run = { at, status: String(input?.status ?? ''), summary: clip(String(input?.summary ?? ''), 1500), next: clip(String(input?.next_step ?? ''), 1500), repeated }
  }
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
          s = { agent: rule.id, file, offset: 0, id: '', cwd: '', byUser: false, requests: [], answer: '', limit: null, succeededAt: 0, askedAt: 0, changedAt: 0, repeatedIn: new Set(), run: null, calls: new Map() }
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
