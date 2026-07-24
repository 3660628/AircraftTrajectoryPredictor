export type JobStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled'

export interface Point3D { east_m: number; north_m: number; up_m: number }
export interface UASConfig {
  vehicle_type: 'fixed-wing' | 'multirotor'; waypoints: Point3D[]; initial_position?: Point3D
  speed_mps?: number; mass_kg?: number; battery_capacity_c?: number; initial_charge_c?: number
  max_duration_s?: number; acceptance_radius_m?: number; terrain_elevation_m?: number
}
export interface SimulationRequest {
  vehicle_family: 'commercial' | 'uas'; route?: string; aircraft?: string; flight_level?: number
  cruise_mach?: number; mass_kg?: number; time_step_seconds?: number
  initial_altitude_m?: number; initial_speed_mps?: number; seed?: number; uas?: UASConfig
}
export interface TrajectorySample {
  name: string; sampleId?: string; id?: string; elapsedTimeSeconds: number
  latitudeDegrees: number; longitudeDegrees: number; altitudeMeters: number
  trueAirSpeedMetersPerSecond?: number | null; groundSpeedMetersPerSecond?: number | null
  groundTrackDegrees?: number | null; quality?: number | null; massKilograms?: number | null
  massKg?: number | null; thrustNewtons?: number | null; dragNewtons?: number | null
}
export interface Artifact { id: string; name: string; media_type: string; size_bytes: number }
export interface SimulationSummary {
  elapsed_time_seconds: number; distance_meters: number; initial_mass_kg: number
  final_mass_kg: number; energy_used_joules?: number | null
  final_battery_state_of_charge?: number | null; termination_reason?: string | null
  flight_type: string; sample_count: number; warnings: string[]
}
export interface SimulationOutput { summary: SimulationSummary; samples: TrajectorySample[]; artifacts: Artifact[] }
export interface ErrorBody { code: string; message: string }
export interface Job {
  id: string; state: JobStatus; created_at: string; updated_at: string
  request: SimulationRequest; error?: ErrorBody | null; result?: SimulationOutput
}
export interface Config {
  host: string; execution_mode: string; bada_configured: boolean; output_root_configured: boolean
}
