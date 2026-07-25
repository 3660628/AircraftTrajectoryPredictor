import type * as GeoJSON from 'geojson'
import type { SimulationOutput, SimulationRequest, TrajectorySample } from '../api/types'

export type AxisMode = 'time' | 'distance' | 'progress'
export type ProfileMetric = 'altitude' | 'speed' | 'mass' | 'forces' | 'quality'

export interface ProfilePoint {
  id: string
  index: number
  timeMinutes: number
  distanceNm: number
  progress: number
  altitudeFeet: number
  speedKnots: number | null
  massKg: number | null
  thrustKn: number | null
  dragKn: number | null
  qualityPercent: number | null
}

export interface TrajectorySummary {
  distanceNm: number
  durationMinutes: number
  fuelBurnKg: number
}

export interface ParameterDifference {
  key: keyof SimulationRequest
  before: SimulationRequest[keyof SimulationRequest] | undefined
  after: SimulationRequest[keyof SimulationRequest] | undefined
}

const METERS_PER_NAUTICAL_MILE = 1_852
const FEET_PER_METER = 3.280_839_895
const KNOTS_PER_METER_PER_SECOND = 1.943_844_492
const EARTH_RADIUS_METERS = 6_371_000

const radians = (degrees: number) => (degrees * Math.PI) / 180

function segmentMeters(a: TrajectorySample, b: TrajectorySample): number {
  const latitudeDelta = radians(b.latitudeDegrees - a.latitudeDegrees)
  const longitudeDelta = radians(b.longitudeDegrees - a.longitudeDegrees)
  const haversine =
    Math.sin(latitudeDelta / 2) ** 2 +
    Math.cos(radians(a.latitudeDegrees)) *
      Math.cos(radians(b.latitudeDegrees)) *
      Math.sin(longitudeDelta / 2) ** 2
  return 2 * EARTH_RADIUS_METERS * Math.asin(Math.sqrt(Math.min(1, haversine)))
}

function sampleIdentifier(sample: TrajectorySample, index: number): string {
  return sample.sampleId || sample.id || `sample-${index}-${sample.elapsedTimeSeconds}`
}

export function toLineString(
  samples: readonly TrajectorySample[],
): GeoJSON.Feature<GeoJSON.LineString> {
  return {
    type: 'Feature',
    properties: {},
    geometry: {
      type: 'LineString',
      coordinates: samples.map((sample) => [sample.longitudeDegrees, sample.latitudeDegrees]),
    },
  }
}

export function toPointCollection(
  samples: readonly TrajectorySample[],
): GeoJSON.FeatureCollection<GeoJSON.Point> {
  return {
    type: 'FeatureCollection',
    features: samples.map((sample, index) => ({
      type: 'Feature',
      properties: {
        sampleId: sampleIdentifier(sample, index),
        name: sample.name,
        index,
        altitudeMeters: sample.altitudeMeters,
      },
      geometry: {
        type: 'Point',
        coordinates: [sample.longitudeDegrees, sample.latitudeDegrees],
      },
    })),
  }
}

export function toProfile(samples: readonly TrajectorySample[]): ProfilePoint[] {
  let cumulativeMeters = 0
  const distanceNm = samples.map((sample, index) => {
    if (index > 0) cumulativeMeters += segmentMeters(samples[index - 1], sample)
    return cumulativeMeters / METERS_PER_NAUTICAL_MILE
  })
  const totalDistanceNm = distanceNm.at(-1) ?? 0

  return samples.map((sample, index) => ({
    id: sampleIdentifier(sample, index),
    index,
    timeMinutes: sample.elapsedTimeSeconds / 60,
    distanceNm: distanceNm[index],
    progress:
      totalDistanceNm > 0
        ? (distanceNm[index] / totalDistanceNm) * 100
        : samples.length > 1
          ? (index / (samples.length - 1)) * 100
          : 0,
    altitudeFeet: sample.altitudeMeters * FEET_PER_METER,
    speedKnots:
      sample.trueAirSpeedMetersPerSecond == null
        ? null
        : sample.trueAirSpeedMetersPerSecond * KNOTS_PER_METER_PER_SECOND,
    massKg: sample.massKilograms ?? sample.massKg ?? null,
    thrustKn: sample.thrustNewtons == null ? null : sample.thrustNewtons / 1_000,
    dragKn: sample.dragNewtons == null ? null : sample.dragNewtons / 1_000,
    qualityPercent: sample.quality == null ? null : sample.quality * 100,
  }))
}

export function axisValue(point: ProfilePoint, axis: AxisMode): number {
  if (axis === 'time') return point.timeMinutes
  if (axis === 'distance') return point.distanceNm
  return point.progress
}

export function summarize(result: SimulationOutput): TrajectorySummary {
  return {
    distanceNm: result.summary.distance_meters / METERS_PER_NAUTICAL_MILE,
    durationMinutes: result.summary.elapsed_time_seconds / 60,
    fuelBurnKg: result.summary.initial_mass_kg - result.summary.final_mass_kg,
  }
}

export function comparisonDelta(
  base: SimulationOutput,
  comparison: SimulationOutput,
): TrajectorySummary {
  const before = summarize(base)
  const after = summarize(comparison)
  return {
    distanceNm: after.distanceNm - before.distanceNm,
    durationMinutes: after.durationMinutes - before.durationMinutes,
    fuelBurnKg: after.fuelBurnKg - before.fuelBurnKg,
  }
}

export function parameterDiff(
  before: SimulationRequest,
  after: SimulationRequest,
): ParameterDifference[] {
  const keys = new Set<keyof SimulationRequest>([
    ...(Object.keys(before) as (keyof SimulationRequest)[]),
    ...(Object.keys(after) as (keyof SimulationRequest)[]),
  ])
  return [...keys]
    .filter((key) => JSON.stringify(before[key]) !== JSON.stringify(after[key]))
    .map((key) => ({ key, before: before[key], after: after[key] }))
}
