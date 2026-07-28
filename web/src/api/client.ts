import type { CardDocument, CompatiblePlatformData, Config, DataSelection, DatasetDescriptor, FullStatePage, JobPage, JobResponse, ModelCapability, Platform, RunManifest, SelectionValidation, SimulationOutput, SimulationRequest, ValidationReport } from './types'

const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? '/api/v1').replace(/\/$/, '')
const API_V2_BASE = (import.meta.env.VITE_API_V2_BASE_URL ?? '/api/v2').replace(/\/$/, '')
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

async function requestFrom<T>(base: string, path: string, init?: RequestInit): Promise<T> {
  const token = sessionToken()
  const response = await fetch(`${base}${path}`, {
    ...init,
    headers: {
      ...(init?.body ? { 'Content-Type': 'application/json' } : {}),
      ...(token ? { 'X-ATP-Session-Token': token } : {}),
      ...init?.headers,
    },
  })
  if (!response.ok) {
    const payload = await response.json().catch(() => null) as { error?: { message?: string }; detail?: Array<{ loc?: Array<string | number>; msg?: string }> | string } | null
    const detail = Array.isArray(payload?.detail)
      ? payload.detail.map(item => `${item.loc?.filter(part => part !== 'body').join('.') || 'request'}: ${item.msg || '输入无效'}`).join('；')
      : payload?.detail
    throw new Error(payload?.error?.message || detail || `API 请求失败 (${response.status})`)
  }
  return response.json() as Promise<T>
}

const request = <T>(path: string, init?: RequestInit) => requestFrom<T>(API_BASE, path, init)
const requestV2 = <T>(path: string, init?: RequestInit) => requestFrom<T>(API_V2_BASE, path, init)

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
  listJobs: (cursor?: string) => request<JobPage>(`/history?limit=50${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`),
  getJob: (id: string) => request<JobResponse>(`/simulations/${encodeURIComponent(id)}`),
  getResult: (id: string) => request<SimulationOutput>(`/simulations/${encodeURIComponent(id)}/result`),
  createJob: (payload: SimulationRequest) => request<JobResponse>('/simulations', {
    method: 'POST', body: JSON.stringify(payload),
  }),
  listDatasets: async (domain?: string, role?: string) => {
    const params = new URLSearchParams(); if (domain) params.set('domain', domain); if (role) params.set('role', role)
    const payload = await requestV2<{ items?: DatasetDescriptor[]; datasets?: DatasetDescriptor[] }>(`/data/catalog?${params}`)
    return payload.items ?? payload.datasets ?? []
  },
  getDataset: (key: string) => requestV2<DatasetDescriptor>(`/data/catalog/${encodeURIComponent(key)}`),
  validateSelection: (selection: DataSelection) => requestV2<SelectionValidation>('/data/selections/validate', { method: 'POST', body: JSON.stringify(selection) }),
  listPlatforms: async () => { const value = await requestV2<{ items: Platform[] }>('/platforms'); return value.items ?? [] },
  getPlatform: (id: string) => requestV2<Platform>(`/platforms/${encodeURIComponent(id)}`),
  getCompatiblePlatformData: (id: string) => requestV2<CompatiblePlatformData>(`/platforms/${encodeURIComponent(id)}/compatible-data`),
  getModelCard: (id: string) => requestV2<CardDocument>(`/models/${encodeURIComponent(id)}/card`),
  getDataCard: (family: string) => requestV2<CardDocument>(`/cards/data/${encodeURIComponent(family)}`),
  listModels: async () => { const value = await requestV2<{ items?: ModelCapability[]; models?: ModelCapability[] }>('/models/capabilities'); return value.items ?? value.models ?? [] },
  getRunManifest: (id: string) => requestV2<RunManifest>(`/simulations/${encodeURIComponent(id)}/manifest`),
  getValidationReport: (id: string) => requestV2<ValidationReport>(`/simulations/${encodeURIComponent(id)}/vv-report`),
  listValidationReports: async () => { const value = await requestV2<{ items?: ValidationReport[]; reports?: ValidationReport[] }>('/vv/reports'); return value.items ?? value.reports ?? [] },
  getFullState: (id: string, offset = 0, limit = 500) => requestV2<FullStatePage>(`/simulations/${encodeURIComponent(id)}/full-state?offset=${offset}&limit=${limit}`),
}


export async function downloadV2(path: string, filename: string): Promise<void> {
  const token = sessionToken()
  const response = await fetch(`${API_V2_BASE}${path}`, { headers: token ? { 'X-ATP-Session-Token': token } : {} })
  if (!response.ok) throw new Error(`下载失败 (${response.status})`)
  const objectUrl = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a'); anchor.href = objectUrl; anchor.download = filename; anchor.click()
  URL.revokeObjectURL(objectUrl)
}
