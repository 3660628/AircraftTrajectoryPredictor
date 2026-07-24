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
from Home.Guidance.WayPointFile import WayPoint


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
                 earth):

        self.className = self.__class__.__name__
        ICAOcode = str(ICAOcode).upper()
        self.ICAOcode = ICAOcode
        self.aircraftFullName = aircraftFullName

        ''' initialize the mother class aircraftConfiguration => is the Chef-d-orchestre '''
        AircraftConfiguration.__init__(self, badaPerformanceFilePath, ICAOcode , atmosphere, earth)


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
        self.constraintTargetTrueAirSpeedMetersSecond = float(targetMetersPerSecond)
        self.constraintTargetMach = None

    def setConstraintMach(self, targetMach):
        self.constraintTargetMach = float(targetMach)
        self.constraintTargetTrueAirSpeedMetersSecond = None

    def setConstraintAltitude(self, targetAltitudeMeters):
        self.constraintTargetAltitudeMeters = float(targetAltitudeMeters)

    def clearConstraintTargets(self):
        self.constraintTargetTrueAirSpeedMetersSecond = None
        self.constraintTargetMach = None
        self.constraintTargetAltitudeMeters = None

    @staticmethod
    def _approachTarget(current, target, maximumChange):
        difference = target - current
        return current + max(-maximumChange, min(maximumChange, difference))

    def _applyConstraintTargets(self, deltaTimeSeconds, initialSpeed, initialAltitude):
        history = self.StateVector.aircraftStateHistory
        if not history:
            return
        values = list(history[-1].values())[0]
        altitude = values[0]
        targetSpeed = getattr(self, "constraintTargetTrueAirSpeedMetersSecond", None)
        targetMach = getattr(self, "constraintTargetMach", None)
        if targetMach is not None:
            targetSpeed = targetMach * self.atmosphere.getSpeedOfSoundMetersPerSecond(altitude)
        if targetSpeed is not None:
            values[1] = self._approachTarget(
                initialSpeed, targetSpeed, self.maximumConstraintAcceleration * deltaTimeSeconds)
        targetAltitude = getattr(self, "constraintTargetAltitudeMeters", None)
        if targetAltitude is not None:
            values[0] = self._approachTarget(
                initialAltitude, targetAltitude, self.maximumConstraintVerticalSpeed * deltaTimeSeconds)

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


    def fly(self, elapsedTimeSeconds,
            deltaTimeSeconds,
            distanceStillToFlyMeters,
            currentPosition,
            distanceToLastFixMeters,
            bankAngleDegrees=0.0,
            wind=None,
            targetTrackDegrees=None,
            maximumGroundDistanceMeters=None):
        '''
        main aircraft entry point : computes for a delta time
        1) the ground distance flown (hence needs a ground speed)
        Needs = ground speed => obtained from TAS and Wind speed
        2) the delta increase - decrease in altitude

        '''
        assert (isinstance(currentPosition, WayPoint))
        effectiveDeltaTimeSeconds = deltaTimeSeconds
        if maximumGroundDistanceMeters is not None:
            if maximumGroundDistanceMeters < 0.0:
                raise ValueError("maximum ground distance must be non-negative")
            import copy
            def predicted_distance(candidateTimeSeconds):
                trial = copy.deepcopy(self)
                return trial.fly(
                    elapsedTimeSeconds, candidateTimeSeconds, distanceStillToFlyMeters,
                    currentPosition, distanceToLastFixMeters, bankAngleDegrees, wind,
                    targetTrackDegrees, None)[1]
            if predicted_distance(effectiveDeltaTimeSeconds) > maximumGroundDistanceMeters:
                lower, upper = 0.0, effectiveDeltaTimeSeconds
                for _ in range(40):
                    midpoint = 0.5 * (lower + upper)
                    if predicted_distance(midpoint) <= maximumGroundDistanceMeters:
                        lower = midpoint
                    else:
                        upper = midpoint
                effectiveDeltaTimeSeconds = lower
        self.lastFlyDeltaTimeSeconds = effectiveDeltaTimeSeconds
        aircraftMassKilograms = self.aircraftMass.getCurrentMassKilograms()
        initialSpeed = self.getCurrentTrueAirSpeedMetersSecond()
        initialAltitude = self.getCurrentAltitudeSeaLevelMeters()
        endOfSimulation, deltaDistanceMeters , altitudeMeters = super(BadaAircraft, self).fly(elapsedTimeSeconds,
                                                                               effectiveDeltaTimeSeconds,
                                                                               aircraftMassKilograms,
                                                                               distanceStillToFlyMeters,
                                                                               currentPosition,
                                                                               distanceToLastFixMeters,
                                                                               bankAngleDegrees)
        self._applyConstraintTargets(effectiveDeltaTimeSeconds, initialSpeed, initialAltitude)
        altitudeMeters = self.getCurrentAltitudeSeaLevelMeters()

        if wind is not None and targetTrackDegrees is not None:
            from Home.Environment.GroundSpeedWind import GroundSpeed
            tas = self.getCurrentTrueAirSpeedMetersSecond()
            deltaDistanceMeters = (GroundSpeed(wind).solveForTrack(tas, targetTrackDegrees)
                                   .groundSpeedMetersPerSecond * effectiveDeltaTimeSeconds)
            history = self.StateVector.aircraftStateHistory
            if history:
                values = list(history[-1].values())[0]
                previous = list(history[-2].values())[0][2] if len(history) > 1 else 0.0
                values[2] = previous + deltaDistanceMeters

        return endOfSimulation, deltaDistanceMeters, altitudeMeters


    def initStateVector(self,
                        elapsedTimeSeconds,
                        trueAirSpeedMetersSecond,
                        airportFieldElevationAboveSeaLevelMeters):

        aircraftMassKilograms = self.aircraftMass.getCurrentMassKilograms()
        self.StateVector.initStateVector(elapsedTimeSeconds,
                                            trueAirSpeedMetersSecond,
                                            airportFieldElevationAboveSeaLevelMeters,
                                            aircraftMassKilograms)


