export type JobStatus = 'queued' | 'running' | 'cancelling' | 'succeeded' | 'failed' | 'cancelled' | 'interrupted'

export interface Point3D { east_m: number; north_m: number; up_m: number }
export interface ScenarioAnchor { latitude_degrees: number; longitude_degrees: number; orthometric_height_m: number; geoid_offset_m: number; horizontal_datum: 'WGS84'; vertical_datum: string }
export interface UASObstacle { center: Point3D; radius_m: number; min_up_m: number; max_up_m: number }
export interface UASConfig {
  vehicle_type: 'fixed-wing' | 'multirotor'; frame_mode?: 'wgs84' | 'local-only'; anchor?: ScenarioAnchor; waypoints: Point3D[]; initial_position?: Point3D
  speed_mps?: number; mass_kg?: number; battery_capacity_c?: number; initial_charge_c?: number
  low_battery_soc?: number | null; low_battery_charge_c?: number | null
  max_duration_s?: number; acceptance_radius_m?: number; terrain_elevation_m?: number
  geofence_min?: Point3D; geofence_max?: Point3D; obstacles?: UASObstacle[]
  dynamics?: 'point_mass_v1' | 'six_dof_v1'; model_id?: string; platform_id?: string; truth_in_loop?: boolean; integration_step_seconds?: number; output_hz?: number; state_retention_policy?: 'output' | 'full'
  wind_east_mps?: number; wind_north_mps?: number
}
export interface AtmosphereConfig {
  delta_isa_kelvin?: number; reference_sea_level_pressure_pascal?: number
  pressure_profile_mode?: 'standard_isa' | 'bada_isa_deviation' | 'hydrostatic_delta_isa'
}
export interface PhysicsConfig {
  mode: 'corrected' | 'legacy' | 'hybrid'; experimental_hybrid_enabled?: boolean; integrator?: 'midpoint'
  event_tolerance_seconds?: number; event_tolerance_meters?: number; event_max_iterations?: number; atmosphere?: AtmosphereConfig
}
interface SimulationRequestBase {
  aircraft?: string; flight_level?: number; cruise_mach?: number; mass_kg?: number; time_step_seconds?: number
  initial_altitude_m?: number; initial_speed_mps?: number; seed?: number
  weather_path?: string; weather_format?: 'netcdf' | 'nc' | 'grib' | 'grib2' | 'grb' | 'grb2'
  weather_boundary_policy?: 'error' | 'clamp'; weather_missing_data_policy?: 'error' | 'nearest'; data?: DataSelection
}
export interface CommercialSimulationRequest extends SimulationRequestBase {
  vehicle_family: 'commercial'; route: string; physics?: PhysicsConfig; uas?: never
}
export interface UASSimulationRequest extends SimulationRequestBase {
  vehicle_family: 'uas'; route?: never; physics?: never; uas: UASConfig
}
export type SimulationRequest = CommercialSimulationRequest | UASSimulationRequest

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
export interface JobResponse {
  id: string; state: JobStatus; created_at: string; updated_at: string
  request: SimulationRequest; error?: ErrorBody | null; implementation_status?: ImplementationStatus
}
export interface JobResponsePage { jobs: JobResponse[]; next_cursor?: string | null }
export interface JobViewModel extends JobResponse { result?: SimulationOutput }
export interface JobPage { jobs: JobViewModel[]; next_cursor?: string | null }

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
export interface RunManifestCode { projectVersion: string; versionSource: 'importlib.metadata' | 'source-fallback'; commit: string; dirty: boolean | 'unknown'; sourceIdentity: string }
export interface RunManifestDataset { key: DatasetKey; role: DatasetRole; claimed_version: string; reported_version: string; verified_version: string; source_revision: string; evidence_completeness: 'complete' | 'partial' | 'unknown'; authority: string; file_digests: Record<string, string>; parser_version: string; [key: string]: unknown }
export interface RunManifestEnvironment { anchor: Record<string, number> | null; crs: string; verticalDatum: string; units: Record<string, string>; [key: string]: unknown }
export interface RunManifest { schemaVersion: '3.0.0'; runId: string | null; code: RunManifestCode; dependencies: { build: Record<string, string>; runtime: Record<string, string> }; environment: RunManifestEnvironment; dataDescriptors: RunManifestDataset[]; context: { seed?: number | null; numericalSettings?: Record<string, unknown>; [key: string]: unknown }; [key: string]: unknown }
export const isRunManifestPinned = (manifest?: RunManifest): boolean => Boolean(manifest && manifest.code.commit !== 'unknown' && manifest.code.dirty === false && manifest.dataDescriptors.length > 0 && manifest.dataDescriptors.every(item => item.evidence_completeness === 'complete' && Object.keys(item.file_digests).length > 0 && item.parser_version) && manifest.context.seed != null && manifest.context.numericalSettings && Object.keys(manifest.context.numericalSettings).length > 0)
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
