import { beforeEach, expect, it, vi } from 'vitest'

beforeEach(() => {
  window.sessionStorage.clear(); window.history.replaceState(null, '', '/'); vi.restoreAllMocks(); vi.resetModules()
})

function json(value: unknown) { return new Response(JSON.stringify(value), { status: 200, headers: { 'Content-Type': 'application/json' } }) }

it('uses the real v1 config and wrapped history contracts', async () => {
  const fetchMock = vi.spyOn(globalThis, 'fetch')
    .mockResolvedValueOnce(json({ host: '127.0.0.1', execution_mode: 'serial', bada_configured: true, output_root_configured: false }))
    .mockResolvedValueOnce(json({ jobs: [{ id: 'j1', state: 'queued' }] }))
  const { api } = await import('./client')
  expect((await api.getConfig()).bada_configured).toBe(true)
  expect((await api.listJobs()).jobs[0].state).toBe('queued')
  expect(fetchMock.mock.calls.map(call => call[0])).toEqual(['/api/v1/config', '/api/v1/history?limit=50'])
})

it('tracks state then fetches result separately and sends token', async () => {
  window.history.replaceState(null, '', '/#session_token=secret-token')
  const fetchMock = vi.spyOn(globalThis, 'fetch')
    .mockResolvedValueOnce(json({ id: 'j1', state: 'succeeded' }))
    .mockResolvedValueOnce(json({ summary: {}, samples: [], artifacts: [] }))
  const { api } = await import('./client')
  expect((await api.getJob('j1')).state).toBe('succeeded')
  await api.getResult('j1')
  expect(fetchMock.mock.calls.map(call => call[0])).toEqual([
    '/api/v1/simulations/j1', '/api/v1/simulations/j1/result',
  ])
  expect(fetchMock.mock.calls[0][1]).toEqual(expect.objectContaining({
    headers: expect.objectContaining({ 'X-ATP-Session-Token': 'secret-token' }),
  }))
  expect(window.location.hash).toBe('')
})

it('uses artifact id URL and token for downloads', async () => {
  window.sessionStorage.setItem('atp-session-token', 'token')
  vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:x')
  vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => undefined)
  const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined)
  const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response('data'))
  const { downloadArtifact } = await import('./client')
  await downloadArtifact('job/a', 'id x', 'result.csv')
  expect(fetchMock).toHaveBeenCalledWith('/api/v1/simulations/job%2Fa/artifacts/id%20x', {
    headers: { 'X-ATP-Session-Token': 'token' },
  })
  expect(click).toHaveBeenCalled()
})


it('shows FastAPI 422 validation details', async () => {
  vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify({ detail: [{ loc: ['body', 'route'], msg: 'Field required', type: 'missing' }] }), { status: 422, headers: { 'Content-Type': 'application/json' } }))
  const { api } = await import('./client')
  await expect(api.createJob({ vehicle_family: 'commercial', route: 'ABC' })).rejects.toThrow('route: Field required')
})
