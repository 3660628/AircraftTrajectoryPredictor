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

  await page.route('**/api/v1/history', async (route) => {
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
  await expect(page.getByLabel('轨迹地图')).toBeVisible()

  await page.getByLabel('选择 smoke-baseline').check()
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
