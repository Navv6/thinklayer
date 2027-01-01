// 에이전트별 한도 감지 규칙. 새 에이전트는 여기에 규칙 하나, agents.test.ts에 기록 예시 하나를 더한다.
// 이어받기만 하는 에이전트는 규칙 없이 플러그인 설정의 순서에 Orca id만 넣으면 된다.
import { homedir } from 'node:os'
import { join } from 'node:path'
import { asked, finished, recorded, resetTime, type Rule } from './session'

const codex: Rule = {
  id: 'codex',
  label: 'Codex',
  root: () => join(process.env.CODEX_HOME || join(homedir(), '.codex'), 'sessions'),
  apply(s, row) {
    const p = row.payload
    if (!p || typeof p !== 'object') return
    if (row.type === 'session_meta') {
      s.id = String(p.id ?? '')
      s.cwd = String(p.cwd ?? '')
      const otherApp = /desktop/i.test(p.originator ?? '') && p.originator !== 'orca_desktop'
      s.byUser = !otherApp && (p.thread_source === 'user' || (p.thread_source === undefined && typeof p.source === 'string'))
    } else if (row.type === 'turn_context') {
      if (p.cwd) s.cwd = String(p.cwd)
    } else if (row.type === 'response_item' && p.type === 'message' && p.role === 'user') {
      const text = (Array.isArray(p.content) ? p.content : [])
        .map((c: any) => (c?.type === 'input_text' ? String(c.text) : ''))
        // Codex가 끼워 넣는 환경 정보와 지침은 사람의 요청이 아니다.
        .filter((t: string) => t.trim() && !/^\s*(<|# AGENTS\.md)/.test(t))
        .join('\n')
      if (text) asked(s, text, Date.parse(row.timestamp) || undefined)
    } else if (row.type === 'event_msg' && p.type === 'task_started') {
      s.limit = null
    } else if (row.type === 'event_msg' && p.type === 'item_completed') {
      const at = Date.parse(row.timestamp) || Date.now()
      const item = p.item ?? {}
      if (item.type === 'FileChange') s.changedAt = at
      else if (item.type === 'McpToolCall' && item.server === 'thinklayer' && !item.error && item.result && !item.result.isError) recorded(s, item.tool, item.arguments, item.result, at)
    } else if (row.type === 'event_msg' && p.type === 'task_complete') {
      const at = Date.parse(row.timestamp) || Date.now()
      // 안내 문구는 바뀔 수 있으므로 감지에는 오류 코드만 쓴다.
      if (p.error?.codex_error_info === 'usage_limit_exceeded') {
        s.limit = { at, until: resetTime(String(p.error.message ?? ''), at) }
      } else if (p.error) s.limit = null
      else finished(s, at, p.last_agent_message)
    }
  }
}

const claude: Rule = {
  id: 'claude',
  label: 'Claude Code',
  root: () => join(process.env.CLAUDE_CONFIG_DIR || join(homedir(), '.claude'), 'projects'),
  apply(s, row) {
    if (row.isSidechain || (row.type !== 'user' && row.type !== 'assistant')) return
    s.id = String(row.sessionId ?? s.id)
    if (row.cwd) s.cwd = String(row.cwd)
    s.byUser = row.entrypoint !== 'claude-desktop'
    const content = row.message?.content
    const text = (typeof content === 'string' ? [content] : Array.isArray(content) ? content.map((c: any) => (c?.type === 'text' ? String(c.text) : '')) : [])
      .map((t: string) => t.replace(/<system-reminder>[\s\S]*?<\/system-reminder>/g, '').trim())
      .filter((t: string) => t && !/^<(command-|local-command|task-notification|bash-)/.test(t))
      .join('\n')
    const at = Date.parse(row.timestamp) || Date.now()
    for (const c of Array.isArray(content) ? content : []) {
      if (c?.type === 'tool_use') {
        const tool = /^mcp__thinklayer__(\w+)$/.exec(c.name ?? '')?.[1]
        if (tool) s.calls.set(c.id, { tool, input: c.input })
        else if (/^(Edit|Write|MultiEdit|NotebookEdit)$/.test(c.name)) s.changedAt = at
      } else if (c?.type === 'tool_result' && s.calls.has(c.tool_use_id)) {
        const call = s.calls.get(c.tool_use_id)!
        s.calls.delete(c.tool_use_id)
        if (!c.is_error) recorded(s, call.tool, call.input, c.content, at)
      }
    }
    if (row.type === 'user') {
      if (text && !row.isMeta) asked(s, text, at)
    } else if (row.isApiErrorMessage) {
      // rate_limit은 잠깐의 요청 과다에도 쓰인다. 풀리는 시각을 알리는 것만 사용 한도다.
      if (row.error === 'rate_limit' && /\blimit\b[\s\S]*\bresets?\b/i.test(text)) s.limit = { at, until: resetTime(text, at) }
    } else if (row.message?.stop_reason === 'end_turn') finished(s, at, text)
  }
}

export const rules: readonly Rule[] = [codex, claude]
export const labelOf = (id: string) => rules.find((r) => r.id === id)?.label ?? id
