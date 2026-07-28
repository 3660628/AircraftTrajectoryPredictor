import { expect, test, type Page, type Route } from '@playwright/test'

const sessionToken = 'e2e-smoke-token'

const jobs = [
  {
    id: 'smoke-baseline',
    state: 'succeeded',
    created_at: '2026-07-25T00:00:00Z',
    updated_at: '2026-07-25T00:01:00Z',
    request: {
      vehicle_family: 'commercial',
      route: 'ADEP/LFBO-ADES/LFPO',
      aircraft: 'A320',
      flight_level: 310,
      cruise_mach: 0.78,
      mass_kg: 62_000,
      time_step_seconds: 1,
    },
    error: null,
  },
  {
    id: 'smoke-comparison',
    state: 'succeeded',
    created_at: '2026-07-25T00:02:00Z',
    updated_at: '2026-07-25T00:03:00Z',
    request: {
      vehicle_family: 'commercial',
      route: 'ADEP/LFBO-ADES/LFPO',
      aircraft: 'A320',
      flight_level: 330,
      cruise_mach: 0.79,
      mass_kg: 61_500,
      time_step_seconds: 1,
    },
    error: null,
  },
]

const results = {
  'smoke-baseline': {
    summary: {
      elapsed_time_seconds: 3_600,
      distance_meters: 740_800,
      initial_mass_kg: 62_000,
      final_mass_kg: 59_500,
      flight_type: 'commercial',
      sample_count: 3,
      warnings: [],
      termination_reason: 'destination_reached',
    },
    samples: [
      {
        name: 'departure',
        sampleId: 'baseline-0',
        elapsedTimeSeconds: 0,
        latitudeDegrees: 43.63,
        longitudeDegrees: 1.37,
        altitudeMeters: 150,
        trueAirSpeedMetersPerSecond: 75,
        massKilograms: 62_000,
        thrustNewtons: 120_000,
        dragNewtons: 45_000,
        quality: 0.98,
      },
      {
        name: 'cruise',
        sampleId: 'baseline-1',
        elapsedTimeSeconds: 1_800,
        latitudeDegrees: 45.1,
        longitudeDegrees: 1.85,
        altitudeMeters: 9_450,
        trueAirSpeedMetersPerSecond: 225,
        massKilograms: 60_700,
        thrustNewtons: 72_000,
        dragNewtons: 70_000,
        quality: 0.96,
      },
      {
        name: 'arrival',
        sampleId: 'baseline-2',
        elapsedTimeSeconds: 3_600,
        latitudeDegrees: 48.72,
        longitudeDegrees: 2.38,
        altitudeMeters: 120,
        trueAirSpeedMetersPerSecond: 68,
        massKilograms: 59_500,
        thrustNewtons: 35_000,
        dragNewtons: 40_000,
        quality: 0.97,
      },
    ],
    artifacts: [],
  },
  'smoke-comparison': {
    summary: {
      elapsed_time_seconds: 3_480,
      distance_meters: 750_060,
      initial_mass_kg: 61_500,
      final_mass_kg: 59_200,
      flight_type: 'commercial',
      sample_count: 3,
      warnings: [],
      termination_reason: 'destination_reached',
    },
    samples: [
      {
        name: 'departure',
        sampleId: 'comparison-0',
        elapsedTimeSeconds: 0,
        latitudeDegrees: 43.63,
        longitudeDegrees: 1.37,
        altitudeMeters: 150,
        trueAirSpeedMetersPerSecond: 75,
        massKilograms: 61_500,
        thrustNewtons: 121_000,
        dragNewtons: 45_000,
        quality: 0.99,
      },
      {
        name: 'cruise',
        sampleId: 'comparison-1',
        elapsedTimeSeconds: 1_740,
        latitudeDegrees: 45.2,
        longitudeDegrees: 1.9,
        altitudeMeters: 10_050,
        trueAirSpeedMetersPerSecond: 230,
        massKilograms: 60_300,
        thrustNewtons: 73_000,
        dragNewtons: 70_500,
        quality: 0.97,
      },
      {
        name: 'arrival',
        sampleId: 'comparison-2',
        elapsedTimeSeconds: 3_480,
        latitudeDegrees: 48.72,
        longitudeDegrees: 2.38,
        altitudeMeters: 120,
        trueAirSpeedMetersPerSecond: 68,
        massKilograms: 59_200,
        thrustNewtons: 34_000,
        dragNewtons: 39_000,
        quality: 0.98,
      },
    ],
    artifacts: [],
  },
}

async function assertToken(route: Route) {
  expect(await route.request().headerValue('x-atp-session-token')).toBe(sessionToken)
}

async function mockApi(page: Page) {
  await page.route('**/api/v1/config', async (route) => {
    await assertToken(route)
    await route.fulfill({
      json: {
        host: '127.0.0.1',
        execution_mode: 'e2e-mock',
        bada_configured: true,
        output_root_configured: true,
      },
    })
  })

  await page.route('**/api/v1/history*', async (route) => {
    await assertToken(route)
    await route.fulfill({ json: { jobs } })
  })

  await page.route('**/api/v1/simulations/*/result', async (route) => {
    await assertToken(route)
    const jobId = decodeURIComponent(new URL(route.request().url()).pathname.split('/').at(-2) ?? '')
    const result = results[jobId as keyof typeof results]

    if (!result) {
      await route.fulfill({ status: 404, json: { error: { message: 'unknown mock job' } } })
      return
    }

    await route.fulfill({ json: result })
  })
}

test('真实 UI 契约可查看轨迹、切换剖面、保存场景并比较任务', async ({ page }) => {
  await mockApi(page)
  await page.goto(`/#session_token=${sessionToken}`)

  await expect(page).not.toHaveURL(/session_token/)
  await expect(page.getByRole('heading', { name: '轨迹规划与性能分析' })).toBeVisible()
  await page.getByLabel('选择 smoke-baseline').check()
  await expect(page.getByLabel('轨迹地图')).toBeVisible()
  await expect(page.getByLabel('轨迹性能剖面图')).toBeVisible()

  await page.getByRole('button', { name: '距离' }).click()
  await expect(page.getByRole('button', { name: '距离' })).toHaveClass(/active/)

  await page.getByRole('button', { name: '数据质量' }).click()
  await expect(page.getByRole('button', { name: '数据质量' })).toHaveClass(/active/)

  await page.getByLabel('场景名称').fill('Smoke 场景')
  await page.getByRole('button', { name: '保存', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Smoke 场景', exact: true })).toBeVisible()

  await page.getByLabel('选择 smoke-comparison').check()

  const comparison = page.locator('.comparison')
  await expect(comparison).toContainText('相对 smoke-baseline 的摘要 delta')
  await expect(comparison).toContainText('航程 +5.0 NM')
  await expect(comparison).toContainText('flight_level: 310 → 330')
})


test('UAS 平台级联、锁定、预检和 overlay selection validation', async ({ page }) => {
  await page.route('**/api/v1/config', route => route.fulfill({ json: { bada_configured: true, execution_mode: 'e2e', output_root_configured: true } }))
  await page.route('**/api/v1/history*', route => route.fulfill({ json: { jobs: [] } }))
  const platform = { platform_id: 'crazyflie_2_1_public_v1', model_id: 'crazyflie_2_1_public_v1', name: 'Crazyflie 2.1 public research model', vehicle_family: 'uas', vehicle_type: 'multirotor', dynamics: 'six_dof_v1', capabilities: { trajectory: true, attitude: false, energy: false, sensors: false }, experimental: true, implementation: 'six_dof_v1', parameter_digest: 'abc', parameter_coverage: { calibration_required: ['battery.capacity_c'] } }
  const common = { format: 'json', source_revision: 'x', content_digest: 'd', file_count: 1, size_bytes: 1, license: { identifier: 'GPL', access: 'allowed', runtime_use: 'allowed', redistribution: 'allowed', derivatives: 'allowed' }, coverage: { platform_id: platform.platform_id }, quality: {}, lineage: { parents: [] } }
  const base = { ...common, key: { domain: 'uas-platform-parameters', source_id: 'atp', dataset_id: platform.platform_id, version: 'v1' }, role: 'runtime-authority', schema: 'platform-parameters-v1' }
  const overlay = { ...common, key: { domain: 'uas-calibration-overlay', source_id: 'local', dataset_id: platform.platform_id, version: 'v1' }, role: 'supplement', schema: 'calibration-overlay-v1' }
  await page.route('**/api/v2/platforms', route => route.fulfill({ json: { items: [platform] } }))
  await page.route('**/api/v2/platforms/crazyflie_2_1_public_v1', route => route.fulfill({ json: platform }))
  await page.route('**/api/v2/platforms/crazyflie_2_1_public_v1/compatible-data', route => route.fulfill({ json: { platform_id: platform.platform_id, items: [base, overlay] } }))
  await page.route('**/api/v2/data/selections/validate', route => route.fulfill({ json: { valid: true, bundle_digest: 'bundle', conflicts: [], warnings: [] } }))
  await page.route('**/api/v2/data/catalog*', route => route.fulfill({ json: { items: [base, overlay] } }))
  await page.route('**/api/v2/models/capabilities', route => route.fulfill({ json: { items: [platform] } }))
  await page.goto(`/#session_token=${sessionToken}`)
  await page.getByLabel('载具类别').selectOption('multirotor-uas')
  await expect(page.getByLabel('平台注册项')).toContainText('Crazyflie 2.1 public research model')
  await page.getByLabel('平台注册项').selectOption(platform.platform_id)
  await expect(page.getByLabel('载具类别')).toBeDisabled()
  await expect(page.getByLabel('动力学')).toBeDisabled()
  await page.getByRole('button', { name: /开始轨迹计算/ }).click()
  await expect(page.getByRole('alert')).toContainText('battery.capacity_c')
  await page.getByRole('checkbox', { name: /local/ }).check()
  const validation = page.waitForRequest('**/api/v2/data/selections/validate')
  await page.getByRole('button', { name: /开始轨迹计算/ }).click()
  await validation
})
