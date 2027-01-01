export type Status = 'plan' | 'develop' | 'verify' | 'done' | 'review' | 'proposal' | 'agreed' | 'deliver' | 'accepted' | 'retro' | 'lost' | 'stopped'
export type Kind = 'internal' | 'simulation' | 'live'

export interface Settings { simulation_enabled: boolean; hint_dismissed: boolean; monthly_target_krw: number | null; budget_krw: number | null }
export interface Timer { id: number; run_id: number | null; project_id: number | null; category: string; started_at: string; project_title: string | null }
export interface Session { settings: Settings; timer: Timer | null; now: string; inbox_count: number; has_demo: boolean; engine_projects: { key: string; name: string }[]; phone_url: string | null }

export interface Brief {
  id: number; project_id: number; project_title: string; goal: string; kind: Kind; label: string; env: string; status: Status; paused: boolean
  is_demo: boolean; due_at: string | null; started_at: string | null; accepted_at: string | null; ended_at: string | null; created_at: string
  target_hours: number | null; cap_hours: number | null; contract_krw: number | null; scenario_key: string | null; scenario_version: number | null
  seed: number | null; persona: string | null; blind: string; representative: boolean; close_reason: string; prior_exposure: boolean
}
export interface ProjectRow extends Brief {
  direct_hours: number; risks: string[]; blocked: string[]; checks_passed: number; checks_total: number; tasks_done: number; tasks_total: number; hourly_krw: number | null
}
export interface Metrics {
  direct_hours: number; by_category: Record<string, number>; agent_hours: number; elapsed_hours: number | null; wait_hours: number; paused_hours: number
  cost_actual: number; cost_estimate: number; cost_unknown: number; cost_count: number; interventions: Record<string, number>; intervention_minutes: number
  work_minutes: number; work_touches: number; checks_passed: number; checks_total: number; blocked: string[]; tasks_done: number; tasks_total: number
  hourly_krw: number | null; risks: string[]
}
export interface Saving { hours: number | null; reason: string }
export interface Message { id: number; author: 'me' | 'customer' | 'system'; body: string; virtual_day: number | null; created_at: string }
export interface Requirement { id: number; title: string; body: string; scope: 'in' | 'out'; acceptance: string; required: boolean; revision: number; source_message_id: number | null }
export interface Baseline { id: number; version: number; reason: string; contract_krw: number | null; due_at: string | null; requirements: Requirement[]; created_at: string }
export interface Change {
  id: number; run_id: number; title: string; body: string; delta_krw: number; delta_hours: number; delta_days: number; revision: number; reason: string
  status: 'pending' | 'held' | 'quoted' | 'agreed' | 'rejected' | 'expired'; expires_vday: number | null; expires_at: string | null; created_at: string
}
export interface Task { priority: 'high' | 'normal' | 'low'; id: number; run_id: number; title: string; est_hours: number | null; due_date: string | null; assignee: string; status: 'todo' | 'doing' | 'blocked' | 'done'; blocked_reason: string; depends_on: number | null; requirement_id: number | null }
export interface AgentSession { id: number; run_id: number; project_id: number; project_title: string; agent: string; started_at: string; ended_at: string; wait_minutes: number; result: string; checkpoint: string; note: string; reference: string; source: string }
export interface Collected {
  agent: string; session_id: string; run_id: number; model: string; started_at: string; ended_at: string; hours: number; turns: number; result: string
  records: { id: number; goal: string; status: string; summary: string; next_step: string; task_ref: string | null; continued: boolean; review: 'passed' | 'failed' | null; reviewed_by: string | null; review_title: string | null }[]
}
export interface ScreenChange { id: number; title: string; detail: string; actor: string; created_at: string; screen: string; size: string; before: number | null; after: number | null }
export interface TestResult { id: number; result: 'pass' | 'fail'; actual: string; evidence: string; reviewer: string; created_at: string }
export interface Test { id: number; title: string; requirement_id: number | null; procedure: string; expected: string; required: boolean; results: TestResult[] }
export interface Artifact { id: number; version: number; name: string; kind: 'csv' | 'reference'; sha256: string; note: string; created_at: string; size: number; reference: string | null }
export interface Grade { passed: boolean; expected: number; correct: number; wrong: number; missing: number; duplicate: number; unknown: number; invalid: number; error?: string; discovery: { found: number; total: number } }
export interface Evaluation { id: number; artifact_id: number; passed: boolean; summary: Grade; created_at: string }
export interface TimeEntry { id: number; run_id: number | null; category: string; started_at: string; ended_at: string | null; note: string; manual: boolean }
export interface Cost { id: number; category: string; basis: 'actual' | 'estimate'; amount_krw: number | null; currency: string; amount_original: number | null; fx_rate: number | null; fx_date: string | null; incurred_on: string; evidence: string; note: string; vendor: string; receipt: string; vat_krw: number | null; fixed_id: number | null }
export type LedgerRow = Cost & { run_id: number | null; project_id: number | null; project_title: string | null }
export interface FixedCost { id: number; name: string; vendor: string; category: string; amount_krw: number; varies: boolean; pay_day: number; start_month: string; end_month: string | null; receipt: string; vat_krw: number | null; note: string }
export interface Audit { id: number; run_id: number; project_id: number; project_title: string; entity: string; action: string; title: string; reason: string; before: Record<string, unknown> | null; after: Record<string, unknown> | null; created_at: string }
export interface Scenario {
  key: string; version: number; title: string; summary: string; source: string; source_note: string; contract_krw: number; duration_days: number; target_hours: number; cap_hours: number
  personas: { key: string; name: string; note: string }[]; files: { name: string; note: string }[]; submission: string
}
export interface Run extends Brief {
  conditions: Record<string, string>; budget_krw: number | null; duration_days: number | null; customer_mode: string; virtual_day: number; due_vday: number | null
  delivered_vday: number | null; delivered_at: string | null; baseline_run_id: number | null; source: string; retro: Record<string, string>; engine_key: string | null
}
export interface Detail {
  can_review_plan: boolean
  plan: null | {
    ai: {
      status: 'off' | 'waiting' | 'pending' | 'running' | 'ready' | 'insufficient' | 'error'
      summary?: string; at?: string; error?: string
      findings?: { task: number; verdict: 'match' | 'partial' | 'different' | 'missing' | 'unknown'; reason: string; sources: string[] }[]
    }
    saved_at: string; goal: string; direct: number | null; elapsed: number | null
    tasks: { id: number; title: string; est_hours: number | null; requirement: string | null; body: string | null; acceptance: string | null }[]
    reviews: Record<string, { verdict: 'match' | 'partial' | 'different' | 'missing'; evidence: string; artifact_id: number | null; at: string }>
  }
  run: Run; runs: Brief[]; peers: { id: number; label: string; project_title: string }[]; metrics: Metrics; readonly: string; next: Status[]; gates: string[]; saving: Saving
  event_no: number; waiting_reply: boolean; messages: Message[]; requirements: Requirement[]; baselines: Baseline[]; changes: Change[]; tasks: Task[]; sessions: AgentSession[]; collected: Collected[]; screens: ScreenChange[]
  interventions: { id: number; kind: string; happened_at: string; minutes: number; note: string; work: boolean }[]
  decisions: { id: number; title: string; options: string; choice: string; reason: string; actor: string; requirement_id: number | null; created_at: string }[]
  costs: Cost[]; tests: Test[]; artifacts: Artifact[]; evaluations: Evaluation[]
  reviews: { id: number; artifact_id: number | null; result: 'accepted' | 'returned'; self_review: boolean; amount_krw: number | null; note: string; created_at: string }[]
  times: TimeEntry[]; holds: string[]; activity: Audit[]; scenario: Scenario | null
}
export type InboxItem =
  | (Change & { type: 'change'; project_id: number; project_title: string; kind: Kind; contract_krw: number | null; target_hours: number | null; due_at: string | null; virtual_day: number; scenario_key: string | null; paused: boolean; is_demo: boolean })
  | (Run & { type: 'acceptance'; gates: string[] })
  | { type: 'proposal'; workspace: string; project: string; project_title: string; key: string; kind: string; confirmed_revision: number | null; revision: number; action: string; title: string; content: string; rationale: string; alternatives: string[]; source: string; actor: string; created_at: string; current_content: string | null }
export interface Block { dow: number | null; on_date: string | null; start_min: number; end_min: number; kind: 'available' | 'work' | 'sleep' | 'exercise' | 'personal' }
export interface Day { date: string; blocks: Block[]; free: [number, number][]; hours: number }
export interface Point { date: string; direct: number; agent: number; cost: number }
export interface Virtual { amount_krw: number; count: number; target_krw: number | null; month: string; rate_at_start: number | null; rate_needed: number | null; hours_left: number; effective_hourly: number | null; spent_hours: number }
