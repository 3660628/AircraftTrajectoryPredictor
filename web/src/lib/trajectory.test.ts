import { describe, expect, it } from 'vitest'
import type { SimulationOutput, TrajectorySample } from '../api/types'
import { demoRequest } from './demo'
import {
  axisValue,
  comparisonDelta,
  parameterDiff,
  summarize,
  toLineString,
  toPointCollection,
  toProfile,
} from './trajectory'

const samples: TrajectorySample[] = [
  {
    name: 'departure',
    sampleId: 'api-0',
    elapsedTimeSeconds: 0,
    latitudeDegrees: 0,
    longitudeDegrees: 0,
    altitudeMeters: 304.8,
    trueAirSpeedMetersPerSecond: 100,
    massKilograms: 10_000,
    thrustNewtons: 12_000,
    dragNewtons: 3_000,
    quality: 0.98,
  },
  {
    name: 'arrival',
    elapsedTimeSeconds: 120,
    latitudeDegrees: 0,
    longitudeDegrees: 1,
    altitudeMeters: 0,
    massKg: 9_500,
  },
]

const result: SimulationOutput = {
  summary: {
    elapsed_time_seconds: 120,
    distance_meters: 1_852,
    initial_mass_kg: 10_000,
    final_mass_kg: 9_500,
    flight_type: 'test',
    sample_count: 2,
    warnings: [],
  },
  samples,
  artifacts: [],
}

describe('GeoJSON trajectory conversion', () => {
  it('uses longitude-latitude order and preserves API sample IDs', () => {
    const line = toLineString(samples)
    const points = toPointCollection(samples)

    expect(line.geometry.coordinates).toEqual([[0, 0], [1, 0]])
    expect(points.features[0].properties?.sampleId).toBe('api-0')
    expect(points.features[1].properties?.sampleId).toBe('sample-1-120')
    expect(points.features[1].geometry.coordinates).toEqual([1, 0])
  })
})

describe('profile conversion', () => {
  it('converts UI units and keeps map/chart sample IDs aligned', () => {
    const profile = toProfile(samples)
    const points = toPointCollection(samples)

    expect(profile[0]).toMatchObject({
      id: 'api-0',
      timeMinutes: 0,
      massKg: 10_000,
      thrustKn: 12,
      dragKn: 3,
      qualityPercent: 98,
    })
    expect(profile[0].altitudeFeet).toBeCloseTo(1_000, 6)
    expect(profile[0].speedKnots).toBeCloseTo(194.384, 3)
    expect(profile[1].massKg).toBe(9_500)
    expect(profile[1].speedKnots).toBeNull()
    expect(profile.map((point) => point.id)).toEqual(
      points.features.map((feature) => feature.properties?.sampleId),
    )
  })

  it('provides time, distance, and progress axes', () => {
    const profile = toProfile(samples)
    expect(axisValue(profile[1], 'time')).toBe(2)
    expect(axisValue(profile[1], 'distance')).toBeCloseTo(60.04, 1)
    expect(axisValue(profile[1], 'progress')).toBe(100)
  })

  it('uses index progress when coordinates do not move', () => {
    const stationary = samples.map((sample) => ({ ...sample, longitudeDegrees: 0 }))
    expect(toProfile(stationary).map((point) => point.progress)).toEqual([0, 100])
  })
})

describe('comparison helpers', () => {
  it('summarizes backend SI values in UI units', () => {
    expect(summarize(result)).toEqual({ distanceNm: 1, durationMinutes: 2, fuelBurnKg: 500 })
    const later = {
      ...result,
      summary: {
        ...result.summary,
        elapsed_time_seconds: 180,
        distance_meters: 3_704,
        final_mass_kg: 9_400,
      },
    }
    expect(comparisonDelta(result, later)).toEqual({
      distanceNm: 1,
      durationMinutes: 1,
      fuelBurnKg: 100,
    })
  })

  it('reports changed, added, and removed request parameters', () => {
    const before = { ...demoRequest, seed: 7 }
    const after = { ...demoRequest, flight_level: 330, initial_altitude_m: 100 }
    expect(parameterDiff(before, after)).toEqual([
      { key: 'flight_level', before: 310, after: 330 },
      { key: 'seed', before: 7, after: undefined },
      { key: 'initial_altitude_m', before: undefined, after: 100 },
    ])
  })
})
