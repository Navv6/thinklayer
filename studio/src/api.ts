import { useCallback, useEffect, useRef, useState } from 'react'

export class ApiError extends Error {
  constructor(message: string, readonly code: string) {
    super(message)
  }
}

export async function api<T>(method: string, path: string, body?: unknown): Promise<T> {
  let res: Response
  try {
    res = await fetch(`/api${path}`, method === 'GET' ? undefined : { method, headers: { 'content-type': 'application/json' }, body: JSON.stringify(body ?? {}) })
  } catch {
    throw new ApiError('Studio 서버에 연결하지 못했습니다. 입력한 내용은 그대로 있습니다. 서버를 확인한 뒤 다시 시도하세요.', 'OFFLINE')
  }
  const data = await res.json().catch(() => null)
  if (!res.ok) throw new ApiError(data?.error?.message ?? '요청을 처리하지 못했습니다.', data?.error?.code ?? 'UNKNOWN')
  return data as T
}

const listeners = new Set<() => void>()
/** 저장에 성공하면 열려 있는 모든 조회를 새로 읽는다. */
export const refresh = () => listeners.forEach((f) => f())

export async function send<T = unknown>(method: string, path: string, body?: unknown): Promise<T> {
  const out = await api<T>(method, path, body)
  refresh()
  return out
}

export function useApi<T>(path: string | null) {
  const [state, set] = useState<{ path: string | null; data?: T; error?: ApiError }>({ path })
  const seq = useRef(0)
  const pending = useRef(false)
  const load = useCallback(() => {
    if (!path) return
    const n = ++seq.current
    pending.current = true
    api<T>('GET', path).then(
      (data) => n === seq.current && set({ path, data }),
      (error: ApiError) => n === seq.current && set((s) => ({ path, data: s.path === path ? s.data : undefined, error })),
    ).finally(() => { if (n === seq.current) pending.current = false })
  }, [path])
  useEffect(() => {
    load()
    listeners.add(load)
    return () => void listeners.delete(load)
  }, [load])
  useEffect(() => {
    // 다른 기기에서 저장한 작업을 조회한다. 입력 문서와 설정은 자동으로 교체하지 않는다.
    if (!path || !/^\/(home|status|projects(\/\d+)?|runs\/\d+\/tasks\/\d+\/trace)(\?|$)/.test(path)) return
    const sync = () => {
      if (document.hidden || pending.current || document.querySelector('dialog[open]')) return
      if (/^\/projects\/\d+/.test(path)) {
        const tab = new URLSearchParams(location.search).get('tab') ?? 'overview'
        if (!['overview', 'plan', 'develop', 'tests'].includes(tab)) return
      }
      load()
    }
    const timer = window.setInterval(sync, 10000)
    document.addEventListener('visibilitychange', sync)
    window.addEventListener('online', sync)
    return () => {
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', sync)
      window.removeEventListener('online', sync)
    }
  }, [path, load])
  return { data: state.path === path ? state.data : undefined, error: state.path === path ? state.error : undefined, reload: load }
}
