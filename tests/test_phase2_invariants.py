import math

import pytest

from Home.BadaAircraftPerformance.BadaAircraftMassFile import AircraftMass
from Home.BadaAircraftPerformance.BadaEngineFile import Engine
from Home.BadaAircraftPerformance.BadaPhysicsFile import (
    compute_airborne_lift_newtons,
    compute_load_factor,
    flight_level_to_msl_meters,
    msl_to_agl_meters,
)
from Home.Guidance.GraphFile import Graph
from Home.Guidance.GreatCircleRouteFile import (
    GreatCircleRoute,
    great_circle_distance_radians,
    interpolate_great_circle,
)
from Home.Guidance.WayPointFile import WayPoint


class _JetEngineType:
    def isJet(self):
        return True

    def isTurboProp(self):
        return False

    def isPiston(self):
        return False


def _engine_with_a320_coefficients():
    engine = Engine.__new__(Engine)
    engine.engineType = _JetEngineType()
    engine.fuelConsumptionCoeff = {
        0: 0.63330,
        1: 859.03,
        2: 9.1340,
        3: 79668.0,
        4: 0.95423,
        5: 0.0,
    }
    return engine


def test_flight_level_uses_pressure_datum_not_departure_elevation():
    expected = 100.0 * 100.0 * 0.3048
    assert flight_level_to_msl_meters(100.0, 0.0) == pytest.approx(expected)
    assert flight_level_to_msl_meters(100.0, 500.0) == pytest.approx(expected)
    assert msl_to_agl_meters(1500.0, 500.0) == pytest.approx(1000.0)


def test_airborne_lift_and_load_include_bank_when_available():
    mass = 10_000.0
    gravity = 9.81
    level_lift = compute_airborne_lift_newtons(mass, gravity)
    banked_lift = compute_airborne_lift_newtons(mass, gravity, bank_angle_degrees=60.0)

    assert level_lift == pytest.approx(mass * gravity)
    assert banked_lift == pytest.approx(2.0 * level_lift)
    assert compute_load_factor(banked_lift, mass, gravity) == pytest.approx(2.0)


def test_bada_fuel_flow_selects_nominal_cruise_and_descent_branches():
    engine = _engine_with_a320_coefficients()
    nominal = engine.computeFuelFlowKilograms(200.0, 50_000.0, 60.0)
    cruise = engine.computeFuelFlowKilograms(200.0, 50_000.0, 60.0, 'cruise')
    descent = engine.computeFuelFlowKilograms(
        200.0, 50_000.0, 60.0, 'descent', 20_000.0
    )

    assert cruise == pytest.approx(0.95423 * nominal)
    assert descent == pytest.approx(9.1340 * (1.0 - 20_000.0 / 79_668.0))
    assert descent != pytest.approx(nominal)


def test_mass_update_is_atomic_and_rejects_invalid_consumption():
    mass = AircraftMass.__new__(AircraftMass)
    mass.className = 'AircraftMass'
    mass.minimumMassKilograms = 50_000.0
    mass.maximumMassKilograms = 80_000.0
    mass.currentMassKilograms = 60_000.0

    assert mass.updateAircraftMassKilograms(1_000.0) == pytest.approx(59_000.0)
    with pytest.raises(ValueError, match='insufficient usable fuel'):
        mass.updateAircraftMassKilograms(10_000.0)
    assert mass.currentMassKilograms == pytest.approx(59_000.0)
    with pytest.raises(ValueError, match='must not be negative'):
        mass.updateAircraftMassKilograms(-1.0)


def test_great_circle_helpers_handle_zero_length_and_antipodes_explicitly():
    assert great_circle_distance_radians(0.0, 0.0, 0.0, 0.0) == pytest.approx(0.0)
    assert interpolate_great_circle(0.0, 0.0, 0.0, 0.0, 0.5) == pytest.approx((0.0, 0.0))
    with pytest.raises(ValueError, match='antipodal'):
        interpolate_great_circle(0.0, 0.0, 0.0, math.pi, 0.5)


class _OvershootingAircraft:
    def isCruiseSpeedReached(self):
        return False

    def getCurrentTrueAirSpeedMetersSecond(self):
        return 100.0

    def fly(self, **kwargs):
        distance = kwargs.get("maximumGroundDistanceMeters", 10_000_000.0)
        self.lastFlyDeltaTimeSeconds = kwargs["deltaTimeSeconds"]
        return False, distance, 1234.0


def test_great_circle_final_step_is_clipped_to_exact_endpoint():
    route = GreatCircleRoute.__new__(GreatCircleRoute)
    Graph.__init__(route)
    route.className = 'GreatCircleRoute'
    route.initialWayPoint = WayPoint('A', 0.0, 0.0, 100.0)
    route.finalWayPoint = WayPoint('B', 0.0, 1.0, 100.0)
    route.aircraft = _OvershootingAircraft()
    route.ptlat1_radians = 0.0
    route.ptlon1_radians = 0.0
    route.ptlat2_radians = 0.0
    route.ptlon2_radians = math.radians(1.0)

    assert route.computeGreatCircle(60.0, 0.0, 1_000_000.0, 1_000_000.0) is False
    final_point = route.getLastVertex().getWeight()
    assert final_point.getLatitudeDegrees() == pytest.approx(0.0)
    assert final_point.getLongitudeDegrees() == pytest.approx(1.0)
    assert final_point.getName() == 'B'


class _ConstantAtmosphere:
    def getAirDensityKilogramsPerCubicMeters(self, altitude_meters):
        return 1.0

    def tas2mach(self, **kwargs):
        return 0.8

    def tas2cas(self, **kwargs):
        return kwargs["tas"]


class _ConstantEarth:
    def getRadiusMeters(self):
        return 6_378_135.0

    def gravity(self, radius_meters, latitude_radians):
        return 9.80665, 0.0


class _NoFuelEngine:
    def computeFuelFlowKilograms(self, *args, **kwargs):
        return 0.0


class _FixedMass:
    def __init__(self, mass_kilograms):
        self.mass_kilograms = mass_kilograms

    def updateAircraftMassKilograms(self, fuel_kilograms):
        self.mass_kilograms -= fuel_kilograms
        return self.mass_kilograms


class _UnitEnergyShare:
    def computeEnergyShareFactor(self, mach):
        return 1.0

    def setConstantMachbelowTropopause(self):
        pass


def _cruise_configuration_for_fly_state():
    from Home.BadaAircraftPerformance.BadaAircraftConfigurationFile import AircraftConfiguration
    from Home.BadaAircraftPerformance.BadaAircraftStateVectorFile import StateVector

    aircraft = AircraftConfiguration.__new__(AircraftConfiguration)
    aircraft.className = "AircraftConfiguration"
    aircraft.aircraftCurrentConfiguration = "cruise"
    aircraft.atmosphere = _ConstantAtmosphere()
    aircraft.earth = _ConstantEarth()
    aircraft.aircraftMass = _FixedMass(10_000.0)
    aircraft.engine = _NoFuelEngine()
    aircraft.energyShareFactor = _UnitEnergyShare()
    aircraft.StateVector = StateVector.__new__(StateVector)
    aircraft.StateVector.className = "StateVector"
    aircraft.StateVector.aircraftICAOcode = "TEST"
    aircraft.StateVector.atmosphere = aircraft.atmosphere
    aircraft.StateVector.aircraftStateHistory = []
    aircraft.StateVector.initStateVector(0.0, 100.0, 3_000.0, 10_000.0)
    aircraft.WingAreaSurfaceSquareMeters = 100.0
    aircraft.MaxOpSpeedCasKnots = 1_000.0
    aircraft.MaxOpAltitudeFeet = 100_000.0
    aircraft.targetCruiseMachNumber = 0.8
    aircraft.targetCruiseAltitudeMslMeters = 3_000.0
    aircraft.cruiseSpeedReached = True
    aircraft.computeThrustNewtons = lambda altitude_feet: 20_000.0
    aircraft.getDragCoeff = lambda phase: (0.02, 0.04)
    aircraft.getWingAreaSurfaceSquareMeters = lambda: 100.0
    aircraft.computeDescentDistanceMeters = lambda speed: 0.0
    return aircraft


def _fly_and_read_load_factor(bank_angle_degrees):
    aircraft = _cruise_configuration_for_fly_state()
    aircraft.fly(
        elapsedTimeSeconds=0.0,
        deltaTimeSeconds=1.0,
        aircraftMassKilograms=10_000.0,
        distanceStillToFlyMeters=1_000_000.0,
        currentPosition=WayPoint("P", 45.0, 2.0, 3_000.0),
        distanceToLastFixMeters=1_000_000.0,
        bankAngleDegrees=bank_angle_degrees,
    )
    state = list(aircraft.StateVector.aircraftStateHistory[-1].values())[0]
    return compute_load_factor(state[8], state[4]), state[9]


def test_actual_fly_state_has_higher_load_in_turn_than_straight_flight():
    straight_load, straight_bank = _fly_and_read_load_factor(0.0)
    turning_load, turning_bank = _fly_and_read_load_factor(30.0)

    assert straight_load == pytest.approx(1.0)
    assert turning_load == pytest.approx(1.0 / math.cos(math.radians(30.0)))
    assert turning_load > straight_load
    assert straight_bank == pytest.approx(0.0)
    assert turning_bank == pytest.approx(30.0)
