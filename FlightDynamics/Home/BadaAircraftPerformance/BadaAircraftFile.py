# -*- coding: UTF-8 -*-
'''
Created on 12 octobre 2014

@author: PASTOR Robert

        Written By:
                Robert PASTOR
                @Email: < robert [--DOT--] pastor0691 (--AT--) orange [--DOT--] fr >

        http://trajectoire-predict.monsite-orange.fr/
        Copyright 2015 Robert PASTOR

        This program is free software; you can redistribute it and/or modify
        it under the terms of the GNU General Public License as published by
        the Free Software Foundation; either version 3 of the License, or
        (at your option) any later version.

        This program is distributed in the hope that it will be useful,
        but WITHOUT ANY WARRANTY; without even the implied warranty of
        MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
        GNU General Public License for more details.

        You should have received a copy of the GNU General Public License
        along with this program.  If not, see <http://www.gnu.org/licenses/>.

'''

from Home.BadaAircraftPerformance.BadaAircraftConfigurationFile import AircraftConfiguration
from Home.BadaAircraftPerformance.BadaPhysicsFile import compute_load_factor
from Home.Environment.AtmosphereModel import geometric_to_geopotential
from Home.Guidance.SimulationResultFile import TrajectorySample
from Home.Guidance.SpeedScheduleFile import SpeedSchedule
from Home.Guidance.WayPointFile import WayPoint
from Home.Simulation.atomic import Event, StepDiagnostics, StepInput, StepProposal, Termination


class BadaAircraft(AircraftConfiguration):
    className = ""

    ICAOcode = ''
    badaPerformanceFile = ''

    WakeTurbulenceCategory = ''
    nbEngines = 0
    engine = None

    def __init__(self,
                 ICAOcode,
                 aircraftFullName,
                 badaPerformanceFilePath,
                 atmosphere,
                 earth,
                 speedSchedule=None,
                 parameterSet=None,
                 physics_config=None):

        self.className = self.__class__.__name__
        ICAOcode = str(ICAOcode).upper()
        self.ICAOcode = ICAOcode
        self.aircraftFullName = aircraftFullName
        from Home.Simulation.physics import PhysicsConfig
        self.physics_config = physics_config or PhysicsConfig()
        if not isinstance(self.physics_config, PhysicsConfig):
            raise TypeError("physics_config must be a PhysicsConfig")
        self.physics_mode = self.physics_config.mode
        self.physics_implementation = self.physics_config.implementation

        ''' initialize the mother class aircraftConfiguration => is the Chef-d-orchestre '''
        AircraftConfiguration.__init__(self, badaPerformanceFilePath, ICAOcode , atmosphere, earth)
        self.speedSchedule = speedSchedule
        if parameterSet is not None:
            self.parameterSet = parameterSet
        self.canonicalTrajectorySamples = []
        self.lastStepProposal = None
        self.lastTerminationReason = None


    def getWakeTurbulenceCategory(self):
        return self.WakeTurbulenceCategory

    def __str__(self):
        strAC = self.className + ' ICAO code= {0}'.format(self.ICAOcode)
        strAC += ' wake Turbulence category= {0}'.format(self.WakeTurbulenceCategory)
        strAC += ' ac full name= {0}'.format(self.aircraftFullName)
        return str(strAC)

    def dump(self):
        print(self.className + ' ICAO code= {0}'.format(self.ICAOcode))
        print(self.className + ' aircraft full name= {0}'.format(self.aircraftFullName))



    maximumConstraintAcceleration = 1.0
    maximumConstraintVerticalSpeed = 15.0

    def setConstraintTrueAirSpeed(self, targetMetersPerSecond):
        target = float(targetMetersPerSecond)
        if self.StateVector.aircraftStateHistory and (
                self.isDescent() or self.isApproach() or self.isLanding()):
            altitude = self.getCurrentAltitudeSeaLevelMeters()
            target_cas_knots = self.atmosphere.tas2cas(
                tas=target, altitude=altitude, speed_units="m/s", alt_units="m"
            ) * 1.9438444924406
            stall_cas_knots = self.computeStallSpeedCasKnots(
                0.0, self.getFlightPathAngleDegrees())
            if target_cas_knots < stall_cas_knots:
                from Home.Guidance.ConstraintsFile import ConstraintUnreachableError
                raise ConstraintUnreachableError(
                    "speed constraint is below the mass/load-adjusted stall boundary")
        self.constraintTargetTrueAirSpeedMetersSecond = target
        self.constraintTargetMach = None

    def setConstraintMach(self, targetMach):
        self.constraintTargetMach = float(targetMach)
        self.constraintTargetTrueAirSpeedMetersSecond = None

    def setConstraintAltitude(self, targetAltitudeMeters):
        """Set a geometric MSL altitude target; pressure levels are unsupported."""
        self.constraintTargetAltitudeMeters = float(targetAltitudeMeters)

    def clearConstraintTargets(self):
        self.constraintTargetTrueAirSpeedMetersSecond = None
        self.constraintTargetMach = None
        self.constraintTargetAltitudeMeters = None

    @staticmethod
    def _approachTarget(current, target, maximumChange):
        difference = target - current
        return current + max(-maximumChange, min(maximumChange, difference))

    def _resolveStepTargets(self, deltaTimeSeconds, initialSpeed, initialAltitude):
        """Resolve commands without mutating the committed state history."""
        targetSpeed = None
        if getattr(self, "speedSchedule", None) is not None:
            targetSpeed = self.speedSchedule.target_true_air_speed(
                self.aircraftCurrentConfiguration, initialAltitude, self.atmosphere)
        constraintSpeed = getattr(self, "constraintTargetTrueAirSpeedMetersSecond", None)
        targetMach = getattr(self, "constraintTargetMach", None)
        if targetMach is not None:
            constraintSpeed = targetMach * self.atmosphere.getSpeedOfSoundMetersPerSecond(
                initialAltitude)
        if constraintSpeed is not None:
            targetSpeed = constraintSpeed
        targetAltitude = getattr(self, "constraintTargetAltitudeMeters", None)
        resolvedSpeed = (self._approachTarget(
            initialSpeed, targetSpeed, self.maximumConstraintAcceleration * deltaTimeSeconds)
            if targetSpeed is not None else None)
        resolvedAltitude = (self._approachTarget(
            initialAltitude, targetAltitude,
            self.maximumConstraintVerticalSpeed * deltaTimeSeconds)
            if targetAltitude is not None else None)
        return resolvedSpeed, resolvedAltitude

    def _applyConstraintTargets(self, deltaTimeSeconds, initialSpeed, initialAltitude):
        """Deprecated compatibility hook; committed history is intentionally immutable."""
        return self._resolveStepTargets(deltaTimeSeconds, initialSpeed, initialAltitude)

    def _applyPreStepTargets(self, deltaTimeSeconds):
        """Deprecated compatibility hook; guidance is now part of :class:`StepInput`."""
        if not self.StateVector.aircraftStateHistory:
            return None, None
        values = tuple(next(iter(self.StateVector.aircraftStateHistory[-1].values())))
        return self._resolveStepTargets(deltaTimeSeconds, values[1], values[0])

    def setSpeedSchedule(self, speedSchedule):
        if speedSchedule is not None and not isinstance(speedSchedule, SpeedSchedule):
            raise TypeError("speed schedule must be a SpeedSchedule")
        self.speedSchedule = speedSchedule

    def setParameterSet(self, parameterSet):
        from Home.BadaAircraftPerformance.BadaParameterSetFile import BadaParameterSet
        if not isinstance(parameterSet, BadaParameterSet):
            raise TypeError("parameter set must be a BadaParameterSet")
        self.parameterSet = parameterSet

    def initializeAirborneState(self, elapsedTimeSeconds, trueAirSpeedMetersSecond,
                                altitudeMeanSeaLevelMeters, configuration="descent"):
        if trueAirSpeedMetersSecond <= 0.0 or altitudeMeanSeaLevelMeters <= 0.0:
            raise ValueError("airborne initial speed and altitude must be positive")
        self.initStateVector(elapsedTimeSeconds, trueAirSpeedMetersSecond,
                             altitudeMeanSeaLevelMeters)
        setters = {"climb": self.setClimbConfiguration,
                   "cruise": self.setCruiseConfiguration,
                   "descent": self.setDescentConfiguration}
        if configuration not in setters:
            raise ValueError("airborne configuration must be climb, cruise, or descent")
        setters[configuration](elapsedTimeSeconds)

    def getLandingLengthMeters(self):
        return self.groundMovement.getLandingLengthMeters()


    def _fly_legacy(self, elapsedTimeSeconds, deltaTimeSeconds,
            distanceStillToFlyMeters, currentPosition, distanceToLastFixMeters,
            bankAngleDegrees=0.0, wind=None, targetTrackDegrees=None,
            airHeadingDegrees=None, maximumGroundDistanceMeters=None,
            boundaryEventId=None, stepEndEventId=None, _legacyRetryDepth=0):
        """Preview, validate, and atomically commit one legacy BADA step."""
        assert isinstance(currentPosition, WayPoint)
        history = self.StateVector.aircraftStateHistory
        if not history:
            raise ValueError("aircraft state must be initialized before fly")
        initial = tuple(next(iter(history[-1].values())))
        effective_dt = float(deltaTimeSeconds)
        if effective_dt <= 0.0:
            raise ValueError("legacy step duration must be positive")
        initial_ground = None
        if wind is not None:
            from Home.Environment.GroundSpeedWind import GroundSpeed
            if airHeadingDegrees is not None:
                initial_ground = GroundSpeed(wind).solve(initial[1], airHeadingDegrees)
            elif targetTrackDegrees is not None:
                initial_ground = GroundSpeed(wind).solveForTrack(initial[1], targetTrackDegrees)
        if maximumGroundDistanceMeters is not None:
            if maximumGroundDistanceMeters < 0.0:
                raise ValueError("maximum ground distance must be non-negative")
            ground_speed = (initial_ground.groundSpeedMetersPerSecond
                            if initial_ground is not None else max(initial[1], 1.0e-12))
            effective_dt = min(effective_dt, maximumGroundDistanceMeters / ground_speed)
        if effective_dt <= 0.0:
            raise ValueError("effective step duration must be positive")
        target_speed, target_altitude = self._resolveStepTargets(
            effective_dt, initial[1], initial[0])
        step_input = StepInput(
            elapsed_time_seconds=elapsedTimeSeconds, requested_dt=deltaTimeSeconds,
            latitude_degrees=currentPosition.getLatitudeDegrees(),
            longitude_degrees=currentPosition.getLongitudeDegrees(),
            altitude_meters=initial[0], true_air_speed_mps=initial[1],
            mass_kg=self.aircraftMass.getCurrentMassKilograms(),
            phase=self.aircraftCurrentConfiguration,
            target_true_air_speed_mps=target_speed, target_altitude_meters=target_altitude,
            target_track_degrees=targetTrackDegrees)
        phase_before = self.aircraftCurrentConfiguration
        scalar_snapshot = {key: value for key, value in self.__dict__.items()
                           if isinstance(value, (str, int, float, bool, type(None)))}
        history_length = len(history)
        mass_before = self.aircraftMass.getCurrentMassKilograms()
        canonical_samples = getattr(self, "canonicalTrajectorySamples", None)
        if canonical_samples is None:
            canonical_samples = []
            self.canonicalTrajectorySamples = canonical_samples
        samples_length = len(canonical_samples)
        energy_mode = getattr(self.energyShareFactor, "currentSpeedConfiguration", None)
        retry_dt = None
        try:
            end, distance, altitude = super(BadaAircraft, self).fly(
                elapsedTimeSeconds, effective_dt, mass_before, distanceStillToFlyMeters,
                currentPosition, distanceToLastFixMeters, bankAngleDegrees,
                horizontalGroundSpeedMetersSecond=(
                    initial_ground.groundSpeedMetersPerSecond
                    if initial_ground is not None else None))
            if len(history) != history_length + 1:
                raise RuntimeError("legacy integrator must propose exactly one state")
            candidate = history[-1]
            values = next(iter(candidate.values()))
            candidate_geometric_altitude = values[0]
            if target_altitude is not None:
                values[0] = target_altitude
                if candidate.pressureAltitudeGeopotentialMeters is not None:
                    candidate.pressureAltitudeGeopotentialMeters += (
                        geometric_to_geopotential(target_altitude)
                        - geometric_to_geopotential(candidate_geometric_altitude)
                    )
            altitude = values[0]
            if target_speed is not None:
                if self.isDescent() or self.isApproach() or self.isLanding():
                    target_cas_knots = self.atmosphere.tas2cas(
                        tas=target_speed, altitude=altitude,
                        speed_units="m/s", alt_units="m") * 1.9438444924406
                    stall_cas_knots = self.computeStallSpeedCasKnots(
                        bankAngleDegrees, values[5])
                    if target_cas_knots < stall_cas_knots:
                        from Home.Guidance.ConstraintsFile import ConstraintUnreachableError
                        raise ConstraintUnreachableError(
                            "resolved speed target is below the mass/load-adjusted "
                            "stall boundary")
                values[1] = target_speed
            # The parent geometry uses the step-start wind solution; preserve that
            # same solution for endpoint and diagnostic metadata.
            solution = initial_ground
            if maximumGroundDistanceMeters is not None and (
                    distance > maximumGroundDistanceMeters
                    + self.physics_config.event_tolerance_meters):
                if _legacyRetryDepth >= self.physics_config.event_max_iterations:
                    raise RuntimeError(
                        "legacy ground-distance bound retry did not converge")
                retry_dt = effective_dt * maximumGroundDistanceMeters / distance
                retry_dt *= 1.0 - 1.0e-12
                raise RuntimeError("retry legacy ground-distance boundary")
            endpoint = currentPosition.getWayPointAtDistanceBearing(
                Name="", DistanceMeters=max(0.0, distance),
                BearingDegrees=(solution.resultingGroundTrackDegrees if solution is not None
                                else targetTrackDegrees if targetTrackDegrees is not None else 0.0))
            endpoint.setAltitudeMeanSeaLevelMeters(altitude)
            if solution is not None:
                candidate.setIntegrationResult(
                    latitudeDegrees=endpoint.getLatitudeDegrees(),
                    longitudeDegrees=endpoint.getLongitudeDegrees(), wind=wind, solution=solution)
            else:
                candidate.latitudeDegrees = endpoint.getLatitudeDegrees()
                candidate.longitudeDegrees = endpoint.getLongitudeDegrees()
                candidate.groundSpeedMetersPerSecond = distance / effective_dt
                candidate.groundTrackDegrees = targetTrackDegrees
                candidate.commandedGroundTrackDegrees = targetTrackDegrees
                candidate.headingDegrees = airHeadingDegrees if airHeadingDegrees is not None else targetTrackDegrees
            termination = Termination.AIRCRAFT_TERMINATED if end else None
            event_list = []
            if (boundaryEventId is not None and maximumGroundDistanceMeters is not None
                    and abs(distance - maximumGroundDistanceMeters)
                    <= self.physics_config.event_tolerance_meters):
                event_list.append(Event(boundaryEventId, elapsedTimeSeconds + effective_dt, False,
                                        {"distanceMeters": maximumGroundDistanceMeters}))
            if stepEndEventId is not None:
                event_list.append(Event(stepEndEventId, elapsedTimeSeconds + effective_dt, False))
            if self.aircraftCurrentConfiguration != phase_before:
                event_list.append(Event(
                    "guidance.configuration-transition",
                    elapsedTimeSeconds + effective_dt, False,
                    {"from": phase_before, "to": self.aircraftCurrentConfiguration}))
            if termination:
                event_list.append(Event(termination.value, elapsedTimeSeconds + effective_dt, True))
            events = tuple(sorted(event_list, key=lambda item: (item.terminal, item.kind)))
            diagnostics = StepDiagnostics(
                effective_dt, deltaTimeSeconds,
                {"thrust": values[6], "drag": values[7], "lift": values[8]}, events)
            proposal = StepProposal(
                step_input, effective_dt, distance, values[0], values[1], values[4],
                self.aircraftCurrentConfiguration, end, termination, diagnostics)
            proposal.validate()
            candidate.effectiveDeltaTimeSeconds = effective_dt
            candidate.kernelImplementation = "legacy"
            candidate.phase = self.aircraftCurrentConfiguration
            candidate.events = events
            candidate.terminationReason = termination.value if termination else None
            self.lastFlyDeltaTimeSeconds = effective_dt
            self.lastStepProposal = proposal
            self.lastTerminationReason = candidate.terminationReason
            if not self.canonicalTrajectorySamples:
                self.canonicalTrajectorySamples.append(self._trajectorySample(
                    history[0], currentPosition, 0.0, None, ()))
            self.canonicalTrajectorySamples.append(self._trajectorySample(
                candidate, endpoint, effective_dt, candidate.terminationReason, events))
            return end, distance, altitude
        except Exception:
            del history[history_length:]
            del self.canonicalTrajectorySamples[samples_length:]
            self.aircraftMass.currentMassKilograms = mass_before
            for key, value in scalar_snapshot.items():
                setattr(self, key, value)
            if energy_mode is not None:
                self.energyShareFactor.currentSpeedConfiguration = energy_mode
            if retry_dt is not None and retry_dt > 0.0:
                return self._fly_legacy(
                    elapsedTimeSeconds, retry_dt, distanceStillToFlyMeters,
                    currentPosition, distanceToLastFixMeters, bankAngleDegrees,
                    wind, targetTrackDegrees, airHeadingDegrees,
                    maximumGroundDistanceMeters, boundaryEventId, stepEndEventId,
                    _legacyRetryDepth + 1)
            raise

    def _trajectorySample(self, state, position, effective_dt, termination, events):
        values = tuple(next(iter(state.values())))
        return TrajectorySample(
            name=position.getName(), elapsedTimeSeconds=state.elapsedTimeSeconds,
            latitudeDegrees=position.getLatitudeDegrees(),
            longitudeDegrees=position.getLongitudeDegrees(), altitudeMeters=values[0],
            trueAirSpeedMetersPerSecond=values[1],
            groundSpeedMetersPerSecond=getattr(state, "groundSpeedMetersPerSecond", values[1]),
            groundTrackDegrees=getattr(state, "groundTrackDegrees", None),
            sampleId=state.sampleId, headingDegrees=getattr(state, "headingDegrees", None),
            windSpeedMetersPerSecond=getattr(state, "windSpeedMetersPerSecond", None),
            windDirectionDegrees=getattr(state, "windDirectionDegrees", None),
            effectiveDeltaTimeSeconds=effective_dt, massKilograms=values[4],
            phase=getattr(state, "phase", self.aircraftCurrentConfiguration),
            thrustNewtons=values[6], dragNewtons=values[7], liftNewtons=values[8],
            events=tuple(events),
            eventIds=tuple(event.kind for event in events),
            commandedGroundTrackDegrees=getattr(state, "commandedGroundTrackDegrees", None),
            resultingGroundTrackDegrees=getattr(state, "groundTrackDegrees", None),
            airHeadingDegrees=getattr(state, "headingDegrees", None),
            terminationReason=termination, stateSequenceNumber=state.sequenceNumber,
            kernelImplementation=getattr(state, "kernelImplementation", None),
            pressureAltitudeGeopotentialMeters=getattr(
                state, "pressureAltitudeGeopotentialMeters", None
            ),
            gravityMetersPerSquareSecond=getattr(
                state, "gravityMetersPerSquareSecond", None
            ),
            loadFactor=getattr(state, "loadFactor", None),
            flightPathAngleEvaluationDegrees=getattr(
                state, "flightPathAngleEvaluationDegrees", None
            ),
            diagnosticEvaluationPoint=getattr(
                state, "diagnosticEvaluationPoint", None
            ))

    def _corrected_runtime(self, current_mass):
        """Build immutable OPF/APF-backed corrected runtime inputs on first use."""
        from pathlib import Path

        from Home.BadaAircraftPerformance.BadaAirlineProcedureFile import (
            load_airline_procedure_schedule,
        )
        from Home.BadaAircraftPerformance.BadaCorrectedDynamicsFile import (
            CorrectedCapabilityError,
        )
        from Home.BadaAircraftPerformance.BadaKernelParametersFile import BadaKernelParameters
        from Home.Environment.AtmosphereModel import AtmosphereModel, AtmosphereProfileMode

        parameters = getattr(self, "_correctedParameters", None)
        if parameters is None:
            performance = getattr(self, "aircraftPerformance", None)
            if performance is None:
                raise CorrectedCapabilityError(
                    "corrected runtime requires a validated aircraftPerformance snapshot"
                )
            parameters = BadaKernelParameters.from_aircraft_performance(
                performance, aircraft_id=self.ICAOcode)
            self._correctedParameters = parameters
        schedule = getattr(self, "speedSchedule", None)
        if schedule is None:
            apf = Path(self.badaPerformanceFilePath).with_suffix(".APF")
            schedule = load_airline_procedure_schedule(
                apf, expected_opf_stem=Path(self.badaPerformanceFilePath).stem,
                current_mass=current_mass / 1000.0,
                engine_type=parameters.engine_type,
            ).schedule
            self.speedSchedule = schedule
        atmosphere_config = self.physics_config.atmosphere
        atmosphere = AtmosphereModel(
            reference_sea_level_pressure_pa=(
                atmosphere_config.reference_sea_level_pressure_pascal),
            delta_isa_k=atmosphere_config.delta_isa_kelvin,
            pressure_profile_mode=AtmosphereProfileMode(
                atmosphere_config.pressure_profile_mode),
        )
        if atmosphere.pressure_profile_mode is not AtmosphereProfileMode.BADA_ISA_DEVIATION:
            from Home.BadaAircraftPerformance.BadaCorrectedDynamicsFile import (
                CorrectedCapabilityError,
            )
            raise CorrectedCapabilityError(
                "corrected BADA production requires BADA_ISA_DEVIATION"
            )
        return parameters, schedule, atmosphere

    @staticmethod
    def _corrected_mode_for_phase(phase, altitude, schedule, atmosphere=None):
        from Home.BadaAircraftPerformance.BadaCorrectedDynamicsFile import (
            CorrectedCapabilityError,
            CorrectedMode,
        )
        from Home.BadaAircraftPerformance.CorrectedBadaPhysicsKernelFile import (
            AerodynamicConfiguration as Config,
        )
        from Home.BadaAircraftPerformance.CorrectedBadaPhysicsKernelFile import (
            FlightPhase,
            SpeedLaw,
        )
        mapping = {
            "departure-ground-run": (FlightPhase.DEPARTURE_GROUND_RUN, Config.TAKEOFF),
            "take-off": (FlightPhase.TAKEOFF, Config.TAKEOFF),
            "initial-climb": (FlightPhase.INITIAL_CLIMB, Config.INITIAL_CLIMB),
            "climb": (FlightPhase.CLIMB, Config.CLEAN),
            "cruise": (FlightPhase.CRUISE, Config.CLEAN),
            "descent": (FlightPhase.DESCENT, Config.CLEAN),
            "approach": (FlightPhase.APPROACH, Config.APPROACH),
            "landing": (FlightPhase.LANDING, Config.LANDING),
            "arrival-ground-run": (FlightPhase.ARRIVAL_GROUND_RUN, Config.LANDING),
        }
        try:
            corrected_phase, configuration = mapping[phase]
        except KeyError as exc:
            raise CorrectedCapabilityError(f"unsupported standard phase: {phase}") from exc
        schedule_phase = ("climb" if corrected_phase in {
            FlightPhase.DEPARTURE_GROUND_RUN, FlightPhase.TAKEOFF,
            FlightPhase.INITIAL_CLIMB, FlightPhase.CLIMB} else
            "cruise" if corrected_phase is FlightPhase.CRUISE else "descent")
        crossover = schedule.crossover_altitudes_feet.get(
            schedule_phase, schedule.crossover_altitude_feet)
        schedule_altitude = (
            atmosphere.state_at(altitude).pressure_altitude_geopotential_m
            if atmosphere is not None else altitude
        )
        speed_law = (SpeedLaw.MACH if crossover is not None
                     and schedule_altitude / 0.3048 >= crossover else SpeedLaw.CAS)
        return CorrectedMode(corrected_phase, configuration, speed_law)

    def _fly_corrected(self, elapsedTimeSeconds, deltaTimeSeconds,
            distanceStillToFlyMeters, currentPosition, distanceToLastFixMeters,
            bankAngleDegrees=0.0, wind=None, targetTrackDegrees=None,
            airHeadingDegrees=None, maximumGroundDistanceMeters=None,
            boundaryEventId=None, stepEndEventId=None):
        """Preview and atomically commit one experimental corrected standard-phase step."""
        import math

        from Home.BadaAircraftPerformance.BadaCorrectedDynamicsFile import CorrectedCapabilityError
        from Home.BadaAircraftPerformance.BadaCorrectedPhaseStepFile import (
            CorrectedPhaseContext,
            advance_phase,
            evaluate_phase_derivative,
        )
        from Home.BadaAircraftPerformance.BadaIntegratorFile import NumericState
        from Home.BadaAircraftPerformance.BadaStepCoordinatorFile import CoordinatedState
        from Home.Environment.GroundSpeedWind import Wind

        history = self.StateVector.aircraftStateHistory
        if not history:
            raise ValueError("aircraft state must be initialized before fly")
        initial_sample = history[-1]
        initial_values = tuple(next(iter(initial_sample.values())))
        mass = self.aircraftMass.getCurrentMassKilograms()
        parameters, schedule, atmosphere = self._corrected_runtime(mass)
        pressure_altitude = (
            self.StateVector.getCurrentPressureAltitudeGeopotentialMeters()
        )
        if pressure_altitude is None:
            pressure_altitude = atmosphere.state_at(
                initial_values[0]
            ).pressure_altitude_geopotential_m
        mode = self._corrected_mode_for_phase(
            self.aircraftCurrentConfiguration, pressure_altitude, schedule)
        stored_mode = getattr(self, "_correctedMode", None)
        if stored_mode is not None and stored_mode.phase.value == self.aircraftCurrentConfiguration:
            mode = stored_mode
        initial = CoordinatedState(
            NumericState.from_dynamics(
                geometric_altitude_m=initial_values[0],
                pressure_altitude_geopotential_m=pressure_altitude,
                tas_mps=max(initial_values[1], 0.1),
                distance_m=initial_values[2], mass_kg=mass,
            ), mode)
        step_wind = wind if wind is not None else Wind()
        departure_elevation = getattr(self, "departureAirportAltitudeMSLmeters", initial.numeric.altitude)
        touchdown = getattr(self, "arrivalRunWayTouchDownWayPoint", None)
        touchdown_elevation = (touchdown.getAltitudeMeanSeaLevelMeters()
                               if touchdown is not None else departure_elevation)
        approach = getattr(self, "approachWayPoint", None)
        approach_altitude = (approach.getAltitudeMeanSeaLevelMeters()
                             if approach is not None else touchdown_elevation + 3000.0 * 0.3048)
        destination_distance = initial.numeric.distance + max(distanceStillToFlyMeters, 0.0)
        context = CorrectedPhaseContext(
            parameters, atmosphere, schedule, currentPosition.getLatitudeDegrees(),
            targetTrackDegrees if targetTrackDegrees is not None else airHeadingDegrees or 0.0,
            step_wind, bankAngleDegrees, departure_elevation, touchdown_elevation,
            self.getTargetCruiseFlightLevelMeters(), approach_altitude,
            destination_distance, parameters.mass.minimum_kg)
        result = advance_phase(
            initial, deltaTimeSeconds, context,
            time_tolerance=self.physics_config.event_tolerance_seconds,
            value_tolerance=self.physics_config.event_tolerance_meters,
            max_iterations=self.physics_config.event_max_iterations,
            maximum_ground_distance_m=maximumGroundDistanceMeters)
        final = result.final_state.numeric
        evaluation = evaluate_phase_derivative(final, result.final_state.mode, context)
        evaluation_gravity = evaluation.gravity_mps2
        lift_gravity = evaluation_gravity if evaluation_gravity is not None else 9.80665
        evaluation_flight_path_angle = 0.0
        distance = final.distance - initial.numeric.distance
        if (maximumGroundDistanceMeters is not None
                and distance > maximumGroundDistanceMeters + self.physics_config.event_tolerance_meters):
            raise CorrectedCapabilityError("corrected step violated ground-distance event bound")
        if result.effective_dt <= 0.0 or distance < 0.0:
            raise CorrectedCapabilityError("corrected step made no positive progress")
        bearing = evaluation.derivative.distance and context.track_degrees
        endpoint = currentPosition.getWayPointAtDistanceBearing(
            Name="", DistanceMeters=distance, BearingDegrees=bearing)
        endpoint.setAltitudeMeanSeaLevelMeters(final.altitude)
        events = [Event(record.event_id, elapsedTimeSeconds + record.time, record.terminal,
                        {"implementation": "corrected", "support": "experimental-supported"})
                  for record in result.event_records]
        phase_before = self.aircraftCurrentConfiguration
        phase_after = result.final_state.mode.phase.value
        if phase_after != phase_before:
            events.append(Event("guidance.configuration-transition",
                                elapsedTimeSeconds + result.effective_dt, False,
                                {"from": phase_before, "to": phase_after,
                                 "implementation": "corrected"}))
        if boundaryEventId and maximumGroundDistanceMeters is not None and (
                distance >= maximumGroundDistanceMeters - self.physics_config.event_tolerance_meters):
            events.append(Event(boundaryEventId, elapsedTimeSeconds + result.effective_dt))
        if stepEndEventId:
            events.append(Event(stepEndEventId, elapsedTimeSeconds + result.effective_dt))
        events = tuple(events)
        terminal_event_ids = {record.event_id for record in result.event_records if record.terminal}
        terminal = result.termination == "terminal"
        aircraft_ended = terminal and (
            phase_after == "arrival-ground-run" or "fuel-envelope" in terminal_event_ids
        )
        termination = Termination.COMPLETED if aircraft_ended else None
        flight_path_angle = math.degrees(math.atan2(
            final.altitude - initial.numeric.altitude, max(distance, 1e-12)))
        remaining = max(0.0, distanceStillToFlyMeters - distance)
        history_length = len(history)
        samples_length = len(self.canonicalTrajectorySamples)
        mass_before = mass
        phase_snapshot = self.aircraftCurrentConfiguration
        corrected_mode_snapshot = getattr(self, "_correctedMode", None)
        try:
            self.StateVector.updateAircraftStateVector(
                elapsedTimeSeconds + result.effective_dt, final.tas, final.altitude,
                final.distance, remaining, final.mass, flight_path_angle,
                evaluation.forces.thrust_newtons, evaluation.forces.drag_newtons,
                final.mass * lift_gravity
                * math.cos(math.radians(evaluation_flight_path_angle))
                / max(math.cos(math.radians(bankAngleDegrees)), 1e-9),
                aircraft_ended, bankAngleDegrees=bankAngleDegrees,
                latitudeDegrees=endpoint.getLatitudeDegrees(),
                longitudeDegrees=endpoint.getLongitudeDegrees(),
                groundSpeedMetersPerSecond=evaluation.derivative.distance,
                groundTrackDegrees=context.track_degrees,
                commandedGroundTrackDegrees=targetTrackDegrees,
                headingDegrees=airHeadingDegrees if airHeadingDegrees is not None else context.track_degrees,
                windSpeedMetersPerSecond=step_wind.windSpeedMetersPerSecond,
                windDirectionDegrees=step_wind.windDirectionDegrees,
                effectiveDeltaTimeSeconds=result.effective_dt, phase=phase_after,
                events=events, terminationReason=termination.value if termination else None,
                kernelImplementation="corrected",
                pressureAltitudeGeopotentialMeters=(
                    final.pressure_altitude_geopotential_m
                ),
                gravityMetersPerSquareSecond=evaluation_gravity,
                loadFactor=(compute_load_factor(
                    final.mass * evaluation_gravity
                    * math.cos(math.radians(evaluation_flight_path_angle))
                    / max(math.cos(math.radians(bankAngleDegrees)), 1e-9),
                    final.mass, evaluation_gravity)
                    if evaluation_gravity is not None else None),
                flightPathAngleEvaluationDegrees=evaluation_flight_path_angle,
                diagnosticEvaluationPoint="step-end")
            candidate = history[-1]
            self.aircraftMass.currentMassKilograms = final.mass
            self.aircraftCurrentConfiguration = phase_after
            self._correctedMode = result.final_state.mode
            proposal = StepProposal(
                StepInput(elapsedTimeSeconds, deltaTimeSeconds,
                          currentPosition.getLatitudeDegrees(), currentPosition.getLongitudeDegrees(),
                          initial.numeric.altitude, initial.numeric.tas, mass, phase_before,
                          target_track_degrees=targetTrackDegrees,
                          pressure_altitude_geopotential_meters=(
                              initial.numeric.pressure_altitude_geopotential_m
                          )),
                result.effective_dt, distance, final.altitude, final.tas, final.mass,
                phase_after, aircraft_ended, termination,
                StepDiagnostics(result.effective_dt, deltaTimeSeconds,
                    {"thrust": evaluation.forces.thrust_newtons,
                     "drag": evaluation.forces.drag_newtons,
                     "lift": candidate.liftNewtons,
                     "energyResidualWatts": evaluation.energy_residual_watts}, events,
                    final.pressure_altitude_geopotential_m),
                final.pressure_altitude_geopotential_m)
            proposal.validate()
            self.lastStepProposal = proposal
            self.lastFlyDeltaTimeSeconds = result.effective_dt
            self.lastTerminationReason = termination.value if termination else None
            if not self.canonicalTrajectorySamples:
                initial_sample.kernelImplementation = "corrected"
                self.canonicalTrajectorySamples.append(self._trajectorySample(
                    initial_sample, currentPosition, 0.0, None, ()))
            self.canonicalTrajectorySamples.append(self._trajectorySample(
                candidate, endpoint, result.effective_dt,
                termination.value if termination else None, events))
            return aircraft_ended, distance, final.altitude
        except Exception:
            del history[history_length:]
            del self.canonicalTrajectorySamples[samples_length:]
            self.aircraftMass.currentMassKilograms = mass_before
            self.aircraftCurrentConfiguration = phase_snapshot
            if corrected_mode_snapshot is None:
                self.__dict__.pop("_correctedMode", None)
            else:
                self._correctedMode = corrected_mode_snapshot
            raise

    def fly(self, *args, **kwargs):
        if self.physics_mode == "legacy":
            return self._fly_legacy(*args, **kwargs)
        if self.physics_mode == "corrected":
            return self._fly_corrected(*args, **kwargs)
        from Home.Simulation.physics import HybridPhysicsError, HybridRejectionReason

        if not self.physics_config.experimental_hybrid_enabled:
            raise HybridPhysicsError(
                HybridRejectionReason.EXPERIMENTAL_DISABLED,
                "set experimental_hybrid_enabled=true to enter corrected preflight",
            )
        try:
            return self._fly_corrected(*args, **kwargs)
        except Exception as exc:
            from Home.BadaAircraftPerformance.BadaCorrectedDynamicsFile import (
                CorrectedCapabilityError,
            )
            from Home.BadaAircraftPerformance.BadaKernelParametersFile import (
                UnsupportedKernelAircraftError,
            )
            from Home.Guidance.SpeedScheduleFile import SpeedScheduleUnavailableError

            reasons = (
                (CorrectedCapabilityError, HybridRejectionReason.CORRECTED_CAPABILITY),
                (UnsupportedKernelAircraftError, HybridRejectionReason.UNSUPPORTED_AIRCRAFT),
                (SpeedScheduleUnavailableError, HybridRejectionReason.SPEED_SCHEDULE_UNAVAILABLE),
            )
            for error_type, reason in reasons:
                if isinstance(exc, error_type):
                    raise HybridPhysicsError(reason, str(exc)) from exc
            raise


    def initStateVector(self,
                        elapsedTimeSeconds,
                        trueAirSpeedMetersSecond,
                        airportFieldElevationAboveSeaLevelMeters):

        aircraftMassKilograms = self.aircraftMass.getCurrentMassKilograms()
        self.StateVector.initStateVector(elapsedTimeSeconds,
                                            trueAirSpeedMetersSecond,
                                            airportFieldElevationAboveSeaLevelMeters,
                                            aircraftMassKilograms)
        if self.physics_mode == "legacy":
            self.StateVector.aircraftStateHistory[
                -1
            ].pressureAltitudeGeopotentialMeters = geometric_to_geopotential(
                airportFieldElevationAboveSeaLevelMeters
            )
        else:
            from Home.Environment.AtmosphereModel import (
                AtmosphereModel,
                AtmosphereProfileMode,
            )
            atmosphere_config = self.physics_config.atmosphere
            model = AtmosphereModel(
                reference_sea_level_pressure_pa=(
                    atmosphere_config.reference_sea_level_pressure_pascal
                ),
                delta_isa_k=atmosphere_config.delta_isa_kelvin,
                pressure_profile_mode=AtmosphereProfileMode(
                    atmosphere_config.pressure_profile_mode
                ),
            )
            self.StateVector.aircraftStateHistory[
                -1
            ].pressureAltitudeGeopotentialMeters = (
                model.state_at(
                    airportFieldElevationAboveSeaLevelMeters
                ).pressure_altitude_geopotential_m
            )


