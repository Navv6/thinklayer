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
  const load = useCallback(() => {
    if (!path) return
    const n = ++seq.current
    api<T>('GET', path).then(
      (data) => n === seq.current && set({ path, data }),
      (error: ApiError) => n === seq.current && set((s) => ({ path, data: s.path === path ? s.data : undefined, error })),
    )
  }, [path])
  useEffect(() => {
    load()
    listeners.add(load)
    return () => void listeners.delete(load)
  }, [load])
  return { data: state.path === path ? state.data : undefined, error: state.path === path ? state.error : undefined, reload: load }
}
