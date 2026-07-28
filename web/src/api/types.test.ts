import { describe, expect, it } from 'vitest'
import { isRunManifestPinned, type JobResponse, type JobViewModel, type RunManifest, type SimulationRequest } from './types'

const manifest: RunManifest = {
  schemaVersion: '3.0.0', runId: 'run',
  code: { projectVersion: '1.0.0', versionSource: 'importlib.metadata', commit: 'a'.repeat(40), dirty: false, sourceIdentity: `git:${'a'.repeat(40)}` },
  dependencies: { build: { project: '1.0.0' }, runtime: { python: '3.12' } },
  environment: { anchor: null, crs: 'EPSG:4326', verticalDatum: 'unknown', units: { position: 'm' } },
  dataDescriptors: [{ key: { domain: 'x', source_id: 's', dataset_id: 'd', version: 'v1' }, role: 'runtime-authority', claimed_version: 'v1', reported_version: 'v1', verified_version: 'v1', source_revision: 'r', evidence_completeness: 'complete', authority: 'runtime-authority', file_digests: { content: 'a'.repeat(64) }, parser_version: '1' }],
  context: { seed: 0, numericalSettings: { timeStepSeconds: 1 } },
}

describe('RunManifest pinning claim', () => {
  it('requires code, data, seed and numerics evidence', () => {
    expect(isRunManifestPinned(manifest)).toBe(true)
    expect(isRunManifestPinned({ ...manifest, code: { ...manifest.code, dirty: true } })).toBe(false)
    expect(isRunManifestPinned({ ...manifest, dataDescriptors: [] })).toBe(false)
    expect(isRunManifestPinned({ ...manifest, context: { seed: 0, numericalSettings: {} } })).toBe(false)
  })
})


describe('simulation wire contract types', () => {
  it('rejects mutually exclusive vehicle-family fields at compile time', () => {
    const commercial: SimulationRequest = { vehicle_family: 'commercial', route: 'ADEP/LFBO-ADES/LFPO', physics: { mode: 'legacy' } }
    const uas: SimulationRequest = { vehicle_family: 'uas', uas: { vehicle_type: 'multirotor', waypoints: [{ east_m: 1, north_m: 0, up_m: 2 }] } }
    // @ts-expect-error UAS requests cannot carry commercial physics
    const uasWithPhysics: SimulationRequest = { ...uas, physics: { mode: 'legacy' } }
    // @ts-expect-error UAS requests cannot carry commercial routes
    const uasWithRoute: SimulationRequest = { ...uas, route: 'ADEP/LFBO-ADES/LFPO' }
    // @ts-expect-error commercial requests cannot carry UAS configuration
    const commercialWithUas: SimulationRequest = { ...commercial, uas: uas.uas }
    expect([uasWithPhysics, uasWithRoute, commercialWithUas]).toHaveLength(3)
  })

  it('keeps wire jobs separate from hydrated view models', () => {
    const wire: JobResponse = { id: 'j1', state: 'queued', created_at: '2026-01-01', updated_at: '2026-01-01', request: { vehicle_family: 'commercial', route: 'ABC' } }
    // @ts-expect-error results come from the separate result endpoint
    wire.result = { summary: {}, samples: [], artifacts: [] }
    const hydrated: JobViewModel = { ...wire, result: undefined }
    expect(hydrated.id).toBe('j1')
  })
})
