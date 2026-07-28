import { expect, test } from '@playwright/test'

const packaged = process.env.ATP_E2E_PACKAGED === '1'
const token = process.env.ATP_E2E_TOKEN ?? 'packaged-e2e-token'
const headers = { 'X-ATP-Session-Token': token }

test.describe('packaged FastAPI lifecycle', () => {
  test.skip(!packaged, 'runs only against the packaged FastAPI server')

  test('health, config, create, poll, result, artifact, cancel and history', async ({ request }) => {
    const health = await request.get('/api/v1/health')
    expect(health.ok()).toBeTruthy()
    expect((await health.json()).status).toBe('ok')

    const config = await request.get('/api/v1/config', { headers })
    expect(config.ok()).toBeTruthy()
    expect((await config.json()).execution_mode).toBe('serial')

    const created = await request.post('/api/v1/simulations', {
      headers,
      data: { route: 'ADEP/LFBO-ADES/LFPO' },
    })
    expect(created.status()).toBe(202)
    const jobId = (await created.json()).id as string

    let job: { state: string } | undefined
    await expect.poll(async () => {
      const response = await request.get(`/api/v1/simulations/${jobId}`, { headers })
      job = await response.json()
      return job?.state
    }).toBe('succeeded')

    const resultResponse = await request.get(`/api/v1/simulations/${jobId}/result`, { headers })
    expect(resultResponse.ok()).toBeTruthy()
    const result = await resultResponse.json()
    expect(result.summary.distance_meters).toBe(1000)
    expect(result.artifacts).toHaveLength(1)

    const artifact = await request.get(
      `/api/v1/simulations/${jobId}/artifacts/${result.artifacts[0].id}`,
      { headers },
    )
    expect(artifact.ok()).toBeTruthy()
    expect(await artifact.text()).toContain('trajectory')

    const cancellable = await request.post('/api/v1/simulations', {
      headers,
      data: { route: 'CANCEL-ME' },
    })
    const cancelId = (await cancellable.json()).id as string
    await expect.poll(async () => {
      const response = await request.get(`/api/v1/simulations/${cancelId}`, { headers })
      return (await response.json()).state
    }).toBe('running')
    const cancelled = await request.post(`/api/v1/simulations/${cancelId}/cancel`, { headers })
    expect(cancelled.ok()).toBeTruthy()
    await expect.poll(async () => {
      const response = await request.get(`/api/v1/simulations/${cancelId}`, { headers })
      return (await response.json()).state
    }).toBe('cancelled')

    const history = await request.get('/api/v1/history', { headers })
    expect(history.ok()).toBeTruthy()
    const ids = (await history.json()).jobs.map((item: { id: string }) => item.id)
    expect(ids).toEqual(expect.arrayContaining([jobId, cancelId]))
  })
})
