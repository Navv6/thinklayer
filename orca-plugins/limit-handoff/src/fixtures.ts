// 시험용 기록. 실제 기록의 구조만 옮겼고 대화 내용은 모두 가상이다.
export type Fixture = {
  open: (id: string, cwd?: string) => string
  ask: (text: string) => string
  limit: (at?: number, message?: string) => string
  done: (at?: number) => string
  /** 편집 도구로 파일을 바꾼 기록. */
  edit: () => string
  /** ThinkLayer 도구 호출과 결과. */
  tool: (name: string, input: object, result?: object, failed?: boolean) => string
  /** 사람이 연 Orca 대화가 아닌 기록(하위 에이전트, 다른 앱). */
  notByUser: (id: string) => string[]
  /** 한도가 아닌 오류. */
  otherError: () => string
}

export const CWD = 'C:\\work\\demo'
const line = (row: object, at = Date.now()) => `${JSON.stringify({ timestamp: new Date(at).toISOString(), ...row })}\n`

const codexMeta = (id: string, cwd: string, extra: object = {}) =>
  line({ type: 'session_meta', payload: { id, cwd, originator: 'orca_desktop', thread_source: 'user', ...extra } })
const codexEnd = (payload: object, at?: number) => line({ type: 'event_msg', payload: { type: 'task_complete', ...payload } }, at)
const codexLimit = (at?: number, message = 'limit') =>
  codexEnd({ last_agent_message: null, error: { message, codex_error_info: 'usage_limit_exceeded' } }, at)

let claudeBase: object = {}
const claudeRow = (type: string, content: unknown, extra: object = {}, at?: number, message: object = {}) =>
  line({ type, isSidechain: false, ...claudeBase, message: { role: type, content, ...message }, ...extra }, at)
const claudeLimit = (at?: number, message = "You've hit your limit · resets 1am (Asia/Seoul)", extra: object = {}) =>
  claudeRow('assistant', [{ type: 'text', text: message }], { isApiErrorMessage: true, error: 'rate_limit', ...extra }, at, { stop_reason: 'stop_sequence' })

export const fixtures: Record<string, Fixture> = {
  codex: {
    open: (id, cwd = CWD) => codexMeta(id, cwd),
    ask: (text) =>
      line({ type: 'event_msg', payload: { type: 'task_started' } }) +
      line({ type: 'response_item', payload: { type: 'message', role: 'user', content: [{ type: 'input_text', text: '<environment_context>x' }, { type: 'input_text', text }] } }),
    limit: codexLimit,
    done: (at) => codexEnd({ last_agent_message: '완료' }, at),
    edit: () => line({ type: 'event_msg', payload: { type: 'item_completed', item: { type: 'FileChange', changes: {} } } }),
    tool: (name, input, result = { id: 1 }, failed = false) => {
      const text = JSON.stringify(result)
      return line({ type: 'event_msg', payload: { type: 'item_completed', item: { type: 'McpToolCall', server: 'thinklayer', tool: name, arguments: input, result: { content: [{ type: 'text', text }], structuredContent: { result: text }, isError: failed } } } })
    },
    notByUser: (id) => [
      codexMeta(id, CWD, { thread_source: 'subagent' }) + codexLimit(),
      codexMeta(`${id}-app`, CWD, { originator: 'Codex Desktop' }) + codexLimit()
    ],
    otherError: () => codexEnd({ last_agent_message: null, error: { message: 'x', codex_error_info: 'server_overloaded' } })
  },
  claude: {
    open: (id, cwd = CWD) => {
      claudeBase = { sessionId: id, cwd, entrypoint: 'orca' }
      return line({ type: 'queue-operation', sessionId: id })
    },
    ask: (text) => claudeRow('user', `<system-reminder>x</system-reminder>\n${text}`),
    limit: claudeLimit,
    done: (at) => claudeRow('assistant', [{ type: 'text', text: '완료' }], {}, at, { stop_reason: 'end_turn' }),
    edit: () => claudeRow('assistant', [{ type: 'tool_use', id: 'e', name: 'Edit', input: {} }]),
    tool: (name, input, result = { id: 1 }, failed = false) =>
      claudeRow('assistant', [{ type: 'tool_use', id: 't', name: `mcp__thinklayer__${name}`, input }]) +
      claudeRow('user', [{ type: 'tool_result', tool_use_id: 't', is_error: failed, content: JSON.stringify({ result: JSON.stringify(result) }) }]),
    notByUser: (id) => [
      claudeRow('user', '하위 작업', { sessionId: id, isSidechain: true }) + claudeLimit(undefined, undefined, { sessionId: id, isSidechain: true }),
      claudeRow('user', '다른 앱', { sessionId: `${id}-app`, entrypoint: 'claude-desktop' }) +
        claudeLimit(undefined, undefined, { sessionId: `${id}-app`, entrypoint: 'claude-desktop' })
    ],
    otherError: () => claudeLimit(undefined, 'Request rejected (429). Try again shortly.')
  }
}
