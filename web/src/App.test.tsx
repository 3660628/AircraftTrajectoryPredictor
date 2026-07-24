import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'
import App from './App'

vi.mock('./components/TrajectoryMap', () => ({ TrajectoryMap: () => <div>map-ready</div> }))
vi.mock('./components/ProfileChart', () => ({ ProfileChart: () => <div>profile-ready</div> }))

beforeEach(() => { window.sessionStorage.setItem('atp-session-token', 'token'); vi.restoreAllMocks() })
const response = (value: unknown, ok = true) => Promise.resolve({ ok, json: () => Promise.resolve(value), text: () => Promise.resolve('') } as Response)

it('loads history and fetches succeeded results during component lifecycle', async () => {
  const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
    const url = String(input)
    if (url.endsWith('/config')) return response({ bada_configured: true, execution_mode: 'serial' })
    if (url.endsWith('/history')) return response({ jobs: [{ id: 'j1', state: 'succeeded', created_at: '2026-01-01', updated_at: '2026-01-01', request: { vehicle_family: 'commercial', route: 'ABC' } }] })
    if (url.endsWith('/simulations/j1/result')) return response({ summary: { elapsed_time_seconds: 1, distance_meters: 2, initial_mass_kg: 3, final_mass_kg: 2, flight_type: 'test', sample_count: 1, warnings: [] }, samples: [{ name: 'A', elapsedTimeSeconds: 0, latitudeDegrees: 0, longitudeDegrees: 0, altitudeMeters: 1 }], artifacts: [] })
    throw new Error(`unexpected fetch ${url}`)
  })
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><App /></QueryClientProvider>)
  expect(await screen.findByText('j1')).toBeInTheDocument()
  expect(await screen.findByText('map-ready')).toBeInTheDocument()
  await waitFor(() => expect(fetchMock).toHaveBeenCalledWith('/api/v1/simulations/j1/result', expect.anything()))
})

it('does not mask API failures with demo jobs', async () => {
  vi.spyOn(globalThis, 'fetch').mockResolvedValue({ ok: false, json: () => Promise.resolve({ error: { message: 'offline' } }) } as Response)
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><App /></QueryClientProvider>)
  expect(await screen.findByText(/未加载演示数据/)).toBeInTheDocument()
  expect(screen.queryByText(/demo-/)).not.toBeInTheDocument()
})
