import type { Config, Job, SimulationOutput, SimulationRequest } from './types'

const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? '/api/v1').replace(/\/$/, '')
const TOKEN_KEY = 'atp-session-token'

function sessionToken(): string | null {
  const fragment = new URLSearchParams(window.location.hash.slice(1))
  const supplied = fragment.get('session_token')
  if (supplied) {
    window.sessionStorage.setItem(TOKEN_KEY, supplied)
    window.history.replaceState(null, '', `${window.location.pathname}${window.location.search}`)
    return supplied
  }
  return window.sessionStorage.getItem(TOKEN_KEY)
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const token = sessionToken()
  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      ...(init?.body ? { 'Content-Type': 'application/json' } : {}),
      ...(token ? { 'X-ATP-Session-Token': token } : {}),
      ...init?.headers,
    },
  })
  if (!response.ok) {
    const payload = await response.json().catch(() => null) as { error?: { message?: string } } | null
    throw new Error(payload?.error?.message || `API 请求失败 (${response.status})`)
  }
  return response.json() as Promise<T>
}

export async function downloadArtifact(jobId: string, artifactId: string, filename: string): Promise<void> {
  const token = sessionToken()
  const path = `${API_BASE}/simulations/${encodeURIComponent(jobId)}/artifacts/${encodeURIComponent(artifactId)}`
  const response = await fetch(path, { headers: token ? { 'X-ATP-Session-Token': token } : {} })
  if (!response.ok) throw new Error(`Artifact 下载失败 (${response.status})`)
  const objectUrl = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = objectUrl; anchor.download = filename; anchor.click(); URL.revokeObjectURL(objectUrl)
}

export const api = {
  getConfig: () => request<Config>('/config'),
  listJobs: async () => (await request<{ jobs: Job[] }>('/history')).jobs,
  getJob: (id: string) => request<Job>(`/simulations/${encodeURIComponent(id)}`),
  getResult: (id: string) => request<SimulationOutput>(`/simulations/${encodeURIComponent(id)}/result`),
  createJob: (payload: SimulationRequest) => request<Job>('/simulations', {
    method: 'POST', body: JSON.stringify(payload),
  }),
}
