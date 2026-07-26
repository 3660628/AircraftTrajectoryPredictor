export type JobStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled'

export interface Point3D { east_m: number; north_m: number; up_m: number }
export interface UASConfig {
  vehicle_type: 'fixed-wing' | 'multirotor'; waypoints: Point3D[]; initial_position?: Point3D
  speed_mps?: number; mass_kg?: number; battery_capacity_c?: number; initial_charge_c?: number
  max_duration_s?: number; acceptance_radius_m?: number; terrain_elevation_m?: number
  dynamics?: 'point_mass_v1' | 'six_dof_v1'; model_id?: string; platform_id?: string; truth_in_loop?: boolean; numerics?: { integrator?: string; step_seconds?: number; tolerances?: Record<string, number> }; sensors?: string[]
  wind_east_mps?: number; wind_north_mps?: number
}
export interface SimulationRequest {
  vehicle_family: 'commercial' | 'uas'; route?: string; aircraft?: string; flight_level?: number
  cruise_mach?: number; mass_kg?: number; time_step_seconds?: number
  initial_altitude_m?: number; initial_speed_mps?: number; seed?: number; uas?: UASConfig
  physics?: { mode: 'corrected' | 'legacy' | 'hybrid'; integrator?: 'midpoint'; event_tolerance_seconds?: number; event_tolerance_meters?: number; event_max_iterations?: number }
  data?: DataSelection; sensors?: string[]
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
  request: SimulationRequest; error?: ErrorBody | null; result?: SimulationOutput; implementation_status?: ImplementationStatus
}
export interface Config {
  host: string; execution_mode: string; bada_configured: boolean; output_root_configured: boolean
}


export type EvidenceVerdict = 'pass' | 'fail' | 'insufficient' | 'not_run'
export type DatasetRole = 'runtime-authority' | 'reference-only' | 'external-oracle' | 'supplement'
export interface DatasetKey { domain: string; source_id: string; dataset_id: string; version: string }
export interface DatasetLicense { identifier: string; access: string; runtime_use: string; redistribution: string; derivatives: string; attribution?: string | null }
export interface DatasetLineage { parents: DatasetKey[]; transformation?: string | null; evidence_digest?: string | null }
export interface DatasetDescriptor {
  key: DatasetKey; role: DatasetRole; format: string; schema: string; source_revision: string
  content_digest: string; file_count: number; size_bytes: number; license: DatasetLicense
  coverage: Record<string, unknown>; quality: Record<string, unknown>; lineage: DatasetLineage
  mutable?: boolean; uri?: string | null
}
export interface DomainSelection { domain: string; keys: DatasetKey[]; merge_policy: 'exclusive' | 'retain-conflicts' | 'overlay-explicit'; overlays?: DatasetKey[] }
export interface DataSelection { domains: DomainSelection[] }
export interface SelectionValidation { valid: boolean; bundle_digest?: string | null; conflicts: string[]; warnings: string[] }
export interface ModelCapability {
  model_id: string; platform_id?: string; name: string; vehicle_family: 'commercial' | 'uas'; vehicle_type?: 'any' | 'fixed-wing' | 'multirotor'; dynamics: string
  capabilities: Record<string, boolean | string>; experimental: boolean; implementation: string
  evidence_status?: Record<string, EvidenceVerdict>; model_card_url?: string | null; data_card_url?: string | null
  model_digest?: string; model_card_digest?: string; data_card_digest?: string; platform_digest?: string
  parameter_digest?: string | null; parameter_coverage?: PlatformParameterCoverage | null
}
export interface PlatformParameterCoverage { total?: number; classifications?: Record<string, number>; calibration_required?: string[] }
export interface PlatformDefinition { platform_id: string; name: string; vehicle_family: 'uas'; vehicle_type: 'any' | 'fixed-wing' | 'multirotor'; dynamics: 'point_mass_v1' | 'six_dof_v1'; model_id?: string | null; capabilities: string[]; experimental: boolean; implementation: string; evidence: Record<string, EvidenceVerdict>; model_card: string; data_card: string; platform_artifact: string }
export interface Platform extends ModelCapability { platform_id: string; definition?: PlatformDefinition }
export interface CompatiblePlatformData { platform_id: string; items: DatasetDescriptor[] }
export interface CardDocument { digest?: string; claims?: Record<string, EvidenceVerdict | boolean | string> | string[]; limitations?: string[]; [key: string]: unknown }
export interface ValidationLayer { verdict: EvidenceVerdict; summary?: string; limitations?: string[]; metrics?: Record<string, number | string | null> }
export interface ValidationReport {
  id?: string; schema_version: number | string; classification: string
  layers: Record<string, ValidationLayer>; limitations: string[]
  claims?: { bada_model_consistency?: boolean; numerical_convergence?: boolean; reality_accuracy?: boolean }
  default_policy?: Record<string, unknown>
}
export interface RunManifest { run_id?: string; code?: Record<string, unknown>; data?: unknown[]; model?: Record<string, unknown>; seed?: number; [key: string]: unknown }
export interface ImplementationStatus {
  implementation: string; experimental: boolean; ground_truth: boolean
  runnable?: EvidenceVerdict; bada_consistency?: EvidenceVerdict; external_consistency?: EvidenceVerdict; reality_accuracy?: EvidenceVerdict
}
export interface FullStateSample {
  time_s: number; position_enu_m?: number[]; velocity_ground_enu_mps?: number[]
  roll_rad?: number; pitch_rad?: number; yaw_rad?: number; euler_rpy_rad?: number[]
  body_rates_frd_radps?: number[]; battery_state_of_charge?: number; state_of_charge?: number
  motor_speeds_radps?: number[]; motor_currents_a?: number[]
  diagnostics?: { bus_voltage_v?: number; bus_current_a?: number; actual_current_a?: number; requested_bus_current_a?: number; energy_limited?: boolean; limited?: boolean; rotors?: Array<{ rpm?: number; current_a?: number; thrust_n?: number; map_query?: unknown }>; rotor_diagnostics?: Array<{ speed_radps?: number; current_a?: number; thrust_n?: number; map_violation?: boolean | string | string[] }>; desired_wrench?: { force?: number[]; moment?: number[] } | number[]; achieved_wrench?: { force?: number[]; moment?: number[] } | number[]; [key: string]: unknown }
}
export interface FullStatePage {
  schema_version: string; units: Record<string, string>; frames: Record<string, string>
  items: FullStateSample[]; offset: number; limit: number; total: number; next_offset?: number | null
}
