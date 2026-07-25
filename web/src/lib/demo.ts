import type { SimulationRequest } from '../api/types'

export const demoRequest: SimulationRequest = {
  vehicle_family: 'commercial',
  route: 'ADEP/LFBO/32R-LMG-RTN-TSU-ADES/LFPO/02',
  aircraft: 'A320',
  flight_level: 310,
  cruise_mach: 0.78,
  mass_kg: 62_000,
  time_step_seconds: 1,
}
