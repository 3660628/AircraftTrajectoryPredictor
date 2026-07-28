'''
@since: Created on 21 mars 2015

@author: PASTOR Robert

        Written By:
                Robert PASTOR
                @Email: < robert [--DOT--] pastor0691 (--AT--) orange [--DOT--] fr >

        @http://trajectoire-predict.monsite-orange.fr/
        @copyright: Copyright 2015 Robert PASTOR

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

import hashlib
import json

from Home.BadaAircraftPerformance.BadaPhysicsFile import compute_load_factor
from Home.Environment.Atmosphere import Atmosphere
from Home.OutputFiles.XlsxOutputFile import XlsxOutput

MeterSecond2Knots = 1.9438444924406
Meter2Feet = 3.2808
Meter2NauticalMiles = 0.000539956803


class AircraftStateSample(dict):
    """One integrated aircraft state with a legacy ``{time: values}`` view.

    The mapping shape and mutable value list intentionally remain available for
    callers that consumed ``aircraftStateHistory`` before structured samples
    were introduced. New code should use the named properties.
    """

    def __init__(self, elapsedTimeSeconds, values, sequenceNumber, **metadata):
        self.elapsedTimeSeconds = float(elapsedTimeSeconds)
        self.sequenceNumber = int(sequenceNumber)
        self._values = values
        self.sampleId = self.makeSampleId(self.sequenceNumber, self.elapsedTimeSeconds)
        self.latitudeDegrees = metadata.get("latitudeDegrees")
        self.longitudeDegrees = metadata.get("longitudeDegrees")
        self.groundSpeedMetersPerSecond = metadata.get("groundSpeedMetersPerSecond")
        self.groundTrackDegrees = metadata.get("groundTrackDegrees")
        self.commandedGroundTrackDegrees = metadata.get("commandedGroundTrackDegrees")
        self.headingDegrees = metadata.get("headingDegrees")
        self.windSpeedMetersPerSecond = metadata.get("windSpeedMetersPerSecond")
        self.windDirectionDegrees = metadata.get("windDirectionDegrees")
        self.effectiveDeltaTimeSeconds = metadata.get("effectiveDeltaTimeSeconds", 0.0)
        self.phase = metadata.get("phase")
        self.events = tuple(metadata.get("events", ()))
        self.terminationReason = metadata.get("terminationReason")
        self.kernelImplementation = metadata.get("kernelImplementation")
        self.pressureAltitudeGeopotentialMeters = metadata.get(
            "pressureAltitudeGeopotentialMeters"
        )
        self.geometricAglMeters = metadata.get("geometricAglMeters")
        self.gravityMetersPerSquareSecond = metadata.get("gravityMetersPerSquareSecond")
        self.loadFactor = metadata.get("loadFactor")
        self.flightPathAngleEvaluationDegrees = metadata.get(
            "flightPathAngleEvaluationDegrees"
        )
        self.diagnosticEvaluationPoint = metadata.get("diagnosticEvaluationPoint")
        super().__init__({self.elapsedTimeSeconds: self._values})

    @staticmethod
    def makeSampleId(sequenceNumber, elapsedTimeSeconds):
        payload = json.dumps([int(sequenceNumber), float(elapsedTimeSeconds)], separators=(",", ":"))
        return "state-" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:20]

    @property
    def geometricAltitudeMeters(self): return self._values[0]
    @property
    def altitudeMeanSeaLevelMeters(self):
        """Compatibility alias for geometricAltitudeMeters."""
        return self.geometricAltitudeMeters
    @property
    def pressureAltitudeGeopotentialMetersRequired(self):
        if self.pressureAltitudeGeopotentialMeters is None:
            raise ValueError("pressure altitude is unavailable for this state sample")
        return self.pressureAltitudeGeopotentialMeters
    @property
    def trueAirSpeedMetersPerSecond(self): return self._values[1]
    @property
    def totalDistanceFlownMeters(self): return self._values[2]
    @property
    def distanceStillToFlyMeters(self): return self._values[3]
    @property
    def aircraftMassKilograms(self): return self._values[4]
    @property
    def flightPathAngleDegrees(self): return self._values[5]
    @property
    def thrustNewtons(self): return self._values[6]
    @property
    def dragNewtons(self): return self._values[7]
    @property
    def liftNewtons(self): return self._values[8]
    @property
    def bankAngleDegrees(self): return self._values[9]

    def setIntegrationResult(self, *, latitudeDegrees, longitudeDegrees, wind, solution):
        """Bind step-end position metadata before exposing the canonical sample."""
        self.latitudeDegrees = float(latitudeDegrees)
        self.longitudeDegrees = float(longitudeDegrees)
        self.groundSpeedMetersPerSecond = float(solution.groundSpeedMetersPerSecond)
        self.groundTrackDegrees = float(solution.resultingGroundTrackDegrees)
        self.commandedGroundTrackDegrees = solution.commandedGroundTrackDegrees
        self.headingDegrees = float(solution.airHeadingDegrees)
        self.windSpeedMetersPerSecond = float(wind.windSpeedMetersPerSecond)
        self.windDirectionDegrees = float(wind.windDirectionDegrees)


class StateVector(object):

    className = ''
    aircraftStateHistory = []

    def __init__(self, aircraftICAOcode, atmosphere):

        self.className = self.__class__.__name__

        assert isinstance(atmosphere, Atmosphere)
        self.atmosphere = atmosphere
        self.aircraftICAOcode = str(aircraftICAOcode).upper()
        self.aircraftStateHistory = []

    @property
    def aircraftStateSamples(self):
        """Preferred structured name for the legacy history collection."""
        return self.aircraftStateHistory


    def initStateVector(self,
                          elapsedTimeSeconds,
                          trueAirSpeedMetersSecond,
                          altitudeMeanSeaLevelMeters,
                          aircraftMassKilograms,
                          totalDistanceFlownMeters = 0.0,
                          distanceStillToFlyMeters = 0.0):

        flightPathAngleDegrees = 0.0
        self.updateAircraftStateVector(elapsedTimeSeconds,
                                                      trueAirSpeedMetersSecond  ,
                                                      altitudeMeanSeaLevelMeters,
                                                      totalDistanceFlownMeters  ,
                                                      distanceStillToFlyMeters  ,
                                                      aircraftMassKilograms     ,
                                                      flightPathAngleDegrees    ,
                                                      thrustNewtons = 0.0       ,
                                                      dragNewtons   = 0.0       ,
                                                      liftNewtons   = 0.0       ,
                                                      endOfSimulation = False)


    def updateAircraftStateVector(self,
                                    elapsedTimeSeconds,
                                    trueAirSpeedMetersPerSecond,
                                    altitudeMeanSeaLevelMeters,
                                    totalDistanceFlownMeters,
                                    distanceStillToFlyMeters,
                                    aircraftMassKilograms,
                                    flightPathAngleDegrees,
                                    thrustNewtons,
                                    dragNewtons,
                                    liftNewtons,
                                    endOfSimulation,
                                    bankAngleDegrees=0.0,
                                    **metadata):

        ''' need to store both TAS and altitude => compute CAS '''
        values = [altitudeMeanSeaLevelMeters,
                                                 trueAirSpeedMetersPerSecond,
                                                 totalDistanceFlownMeters,
                                                 distanceStillToFlyMeters,
                                                 aircraftMassKilograms,
                                                 flightPathAngleDegrees,
                                                 thrustNewtons,
                                                 dragNewtons,
                                                 liftNewtons,
                                                 bankAngleDegrees ]
        self.aircraftStateHistory.append(AircraftStateSample(
            elapsedTimeSeconds, values, len(self.aircraftStateHistory), **metadata))


    def getCurrentGeometricAltitudeMeters(self):
        if self.aircraftStateHistory:
            return self.aircraftStateHistory[-1].geometricAltitudeMeters
        return 0.0


    def getCurrentAltitudeSeaLevelMeters(self):
        """Compatibility alias for getCurrentGeometricAltitudeMeters."""
        return self.getCurrentGeometricAltitudeMeters()


    def getCurrentPressureAltitudeGeopotentialMeters(self):
        if not self.aircraftStateHistory:
            return None
        return getattr(
            self.aircraftStateHistory[-1], "pressureAltitudeGeopotentialMeters", None
        )


    def getCurrentTrueAirSpeedMetersSecond(self):
        if len(self.aircraftStateHistory) > 0:
            ''' each recorded value is a dictionary '''
            ''' values() retrieves a list with one element - take the one with index = 0 '''
            lastDict = self.aircraftStateHistory[-1]
            values = list(lastDict.values())[0]
            trueAirSpeedMetersSecond =  values[1]
            return trueAirSpeedMetersSecond
        else:
            raise ValueError(self.className + ': speed history is empty')


    def getCurrentDistanceFlownMeters(self):
        if len(self.aircraftStateHistory) > 0:
            lastDict = self.aircraftStateHistory[-1]
            values = list(lastDict.values())[0]
            currentDistanceMeters = values[2]
            return currentDistanceMeters
        else:
            return 0.0


    def getFlightPathAngleDegrees(self):
        if len(self.aircraftStateHistory) > 0:
            lastDict = self.aircraftStateHistory[-1]
            values = list(lastDict.values())[0]
            flightPathAngleDegrees = values[5]
            return flightPathAngleDegrees
        else:
            return 0.0


    def createStateVectorHistoryFile(self, filePrefix):
        if isinstance(filePrefix, str) and len(filePrefix)>0:
            fileName = self.aircraftICAOcode + '-' + filePrefix + '-Altitude-MSL-Speed-History'
        else:
            fileName = self.aircraftICAOcode +  '-Altitude-MSL-Speed-History'

        xlsxOutput = XlsxOutput(fileName)
        xlsxOutput.writeHeaders(['elapsed-time-seconds',

                                'altitude-MSL-meters',
                                 'altitude-MSL-feet',

                                 'true-air-speed-meters-second',
                                 'true-air-speed-knots',

                                 'calibrated-air-speed-knots',
                                 'mach',
                                 'rate-of-climb-descent-feet-minute',

                                 'distance-flown-nautical-miles',
                                 'distance-to-fly-nautical-miles',

                                 'aircraft-mass-kilograms'      ,
                                 'flight-path-angle-degrees'    ,

                                 'thrust-newtons'               ,
                                 'drag-newtons'                 ,
                                 'lift-newtons'                 ,

                                 'load-factor-g'
                                 ])

        previousAltitudeMeanSeaLevelFeet = 0.0
        previousElapsedTimeSeconds = 0.0
        cumulatedDistanceFlownNautics = 0.0

        for stateVectorHistory in self.aircraftStateHistory:
            for elapsedTimeSeconds, valueList in stateVectorHistory.items():

                ''' altitude '''
                altitudeMeanSeaLevelMeters = valueList[0]
                altitudeMeanSeaLevelFeet = altitudeMeanSeaLevelMeters * Meter2Feet

                ''' speeds '''
                trueAirSpeedMetersSecond = valueList[1]
                trueAirSpeedKnots = trueAirSpeedMetersSecond * MeterSecond2Knots

                ''' total distance flown in Meters '''
                totalDistanceFlownMeters = valueList[2]
                cumulatedDistanceFlownNautics = totalDistanceFlownMeters * Meter2NauticalMiles

                distanceStillToFlyMeters = valueList[3]
                distanceStillToFlyNautics = distanceStillToFlyMeters * Meter2NauticalMiles

                ''' aircraft Mass History in Kilograms '''
                aircraftMassKilograms = valueList[4]
                flightPathAngleDegrees = valueList[5]

                thrustNewtons = valueList[6]
                dragNewtons = valueList[7]
                liftNewtons = valueList[8]
                loadFactor = getattr(stateVectorHistory, "loadFactor", None)
                if loadFactor is None:
                    loadFactor = compute_load_factor(liftNewtons, aircraftMassKilograms)

                calibratedAirSpeedMetersSecond = self.atmosphere.tas2cas(tas = trueAirSpeedMetersSecond,
                                                  altitude = altitudeMeanSeaLevelMeters,
                                                  speed_units = 'm/s',
                                                  alt_units='m' )
                calibratesAirSpeedKnots = calibratedAirSpeedMetersSecond * MeterSecond2Knots
                mach = self.atmosphere.tas2mach(tas = trueAirSpeedMetersSecond,
                                altitude = altitudeMeanSeaLevelMeters,
                                speed_units='m/s',
                                alt_units='m')

                if (elapsedTimeSeconds-previousElapsedTimeSeconds)>0.0:
                    rateOfClimbDescentFeetMinute = (altitudeMeanSeaLevelFeet-previousAltitudeMeanSeaLevelFeet)/ ((elapsedTimeSeconds-previousElapsedTimeSeconds)/60.)
                else:
                    rateOfClimbDescentFeetMinute = 0.0
                previousAltitudeMeanSeaLevelFeet = altitudeMeanSeaLevelFeet

                previousElapsedTimeSeconds = elapsedTimeSeconds
                xlsxOutput.writeFifteenFloatValues(elapsedTimeSeconds,
                                                 altitudeMeanSeaLevelMeters,
                                                 altitudeMeanSeaLevelFeet,

                                                 trueAirSpeedMetersSecond,
                                                 trueAirSpeedKnots,
                                                 calibratesAirSpeedKnots,
                                                 mach,
                                                 rateOfClimbDescentFeetMinute,

                                                 cumulatedDistanceFlownNautics,
                                                 distanceStillToFlyNautics,

                                                 aircraftMassKilograms,
                                                 flightPathAngleDegrees,

                                                 thrustNewtons          ,
                                                 dragNewtons            ,
                                                 liftNewtons            ,
                                                 loadFactor)
        xlsxOutput.close()


