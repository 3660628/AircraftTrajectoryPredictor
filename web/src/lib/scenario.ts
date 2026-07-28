import type { ModelCapability, SimulationRequest } from '../api/types'

export function selectModel(value: SimulationRequest, model: ModelCapability): SimulationRequest {
  if (model.vehicle_family === 'uas') return {
    vehicle_family: 'uas', aircraft: value.aircraft, time_step_seconds: value.time_step_seconds, seed: value.seed, data: value.data,
    uas: { vehicle_type: model.vehicle_type === 'multirotor' ? 'multirotor' : 'fixed-wing', waypoints: value.vehicle_family === 'uas' ? value.uas.waypoints : [{ east_m: 500, north_m: 0, up_m: 20 }], dynamics: model.dynamics as 'point_mass_v1' | 'six_dof_v1', model_id: model.dynamics === 'six_dof_v1' ? model.model_id : undefined, platform_id: model.dynamics === 'six_dof_v1' ? model.platform_id : undefined },
  }
  return {
    vehicle_family: 'commercial', route: value.vehicle_family === 'commercial' ? value.route : 'ADEP/LFBO-ADES/LFPO', aircraft: value.aircraft, flight_level: value.flight_level, cruise_mach: value.cruise_mach, mass_kg: value.mass_kg, time_step_seconds: value.time_step_seconds, seed: value.seed, data: value.data,
    physics: { mode: model.model_id.includes('corrected') ? 'corrected' : model.model_id.includes('hybrid') ? 'hybrid' : 'legacy' },
  }
}
