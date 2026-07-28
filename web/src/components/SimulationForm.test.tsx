import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { demoRequest } from '../lib/demo'
import { selectModel } from '../lib/scenario'
import { SimulationForm } from './SimulationForm'

describe('SimulationForm', () => {
  it('validates route and submits typed request', async () => {
    const user = userEvent.setup(); const submit = vi.fn()
    render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><SimulationForm defaults={demoRequest} onSubmit={submit} /></QueryClientProvider>)
    const route = screen.getByLabelText('航路')
    await user.clear(route); await user.click(screen.getByRole('button', { name: /开始轨迹计算/ }))
    expect(await screen.findByText('请输入有效航路')).toBeInTheDocument()
    await user.type(route, 'ADEP/LFBO/32R-ADES/LFPO/02'); await user.click(screen.getByRole('button', { name: /开始轨迹计算/ }))
    expect(submit).toHaveBeenCalledWith(expect.objectContaining({ aircraft: 'A320', flight_level: 310 }))
  })
})


describe('vehicle family switching', () => {
  it('clears mutually exclusive fields across a commercial/UAS round trip', () => {
    const uas = selectModel(demoRequest, { model_id: 'uas-six', platform_id: 'p1', name: 'UAS', vehicle_family: 'uas', vehicle_type: 'multirotor', dynamics: 'six_dof_v1', capabilities: {}, experimental: true, implementation: 'test' })
    expect(uas.vehicle_family).toBe('uas')
    expect('route' in uas).toBe(false)
    expect('physics' in uas).toBe(false)
    const commercial = selectModel(uas, { model_id: 'bada-corrected', name: 'BADA', vehicle_family: 'commercial', dynamics: 'point_mass', capabilities: {}, experimental: false, implementation: 'test' })
    expect(commercial.vehicle_family).toBe('commercial')
    expect('uas' in commercial).toBe(false)
    expect(commercial.physics?.mode).toBe('corrected')
  })
})
