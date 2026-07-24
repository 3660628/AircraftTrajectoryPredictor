# -*- coding: UTF-8 -*-
'''
Created on 13 decembre 2014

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


A great circle of a sphere, also known as an ortho-drome or Riemannian circle,
it is the intersection of the sphere and a plane which passes through the center point of the sphere.

 This partial case of a circle of a sphere is opposed to a small circle,
 the intersection of the sphere and a plane which does not pass through the center.
  Any diameter of any great circle coincides with a diameter of the sphere,
  and therefore all great circles have the same circumference as each other,
  and have the same center as the sphere.

  A great circle is the largest circle that can be drawn on any given sphere.
  Every circle in Euclidean 3-space is a great circle of exactly one sphere.

For any two points on the surface of a sphere there is a unique great circle through the two points.
An exception is a pair of antipodal points, for which there are infinitely many great circles.

The minor arc of a great circle between two points is the shortest surface-path between them.
In this sense the minor arc is analogous to "straight lines" in spherical geometry.

The length of the minor arc of a great circle is taken as the distance
between two points on a surface of a sphere in Riemannian geometry.

The great circles are the geodesics of the sphere.

'''

import math
import time

from Home.Environment.Atmosphere import Atmosphere
from Home.Environment.Earth import Earth
from Home.Environment.GroundSpeedWind import GroundSpeed, StillAirWindField

from Home.Environment.WayPointsDatabaseFile import WayPointsDatabase
from Home.Environment.AirportDatabaseFile import  AirportsDatabase

from Home.Guidance.WayPointFile import WayPoint

from Home.BadaAircraftPerformance.BadaAircraftDatabaseFile import BadaAircraftDatabase
from Home.BadaAircraftPerformance.BadaAircraftFile import BadaAircraft

from Home.Guidance.GraphFile import Graph

EarthMeanRadiusMeters = 6378135.0 # earth’s radius in meters
Meter2Feet = 3.2808399 # one meter approx == 3 feet (3 feet 3⅜ inches)
Meter2NauticalMiles = 0.000539956803 # nautical mile


def great_circle_distance_radians(lat1_radians, lon1_radians, lat2_radians, lon2_radians):
    haversine = (math.sin((lat1_radians - lat2_radians) / 2.0) ** 2
                 + math.cos(lat1_radians) * math.cos(lat2_radians)
                 * math.sin((lon1_radians - lon2_radians) / 2.0) ** 2)
    return 2.0 * math.asin(math.sqrt(min(1.0, max(0.0, haversine))))


def interpolate_great_circle(lat1_radians, lon1_radians,
                             lat2_radians, lon2_radians, fraction):
    distance_radians = great_circle_distance_radians(
        lat1_radians, lon1_radians, lat2_radians, lon2_radians
    )
    if distance_radians <= 1.0e-12:
        return lat2_radians, lon2_radians
    if abs(math.pi - distance_radians) <= 1.0e-10:
        raise ValueError('great-circle path is undefined for antipodal waypoints')
    fraction = min(1.0, max(0.0, fraction))
    denominator = math.sin(distance_radians)
    a_weight = math.sin((1.0 - fraction) * distance_radians) / denominator
    b_weight = math.sin(fraction * distance_radians) / denominator
    x = a_weight * math.cos(lat1_radians) * math.cos(lon1_radians) + b_weight * math.cos(lat2_radians) * math.cos(lon2_radians)
    y = a_weight * math.cos(lat1_radians) * math.sin(lon1_radians) + b_weight * math.cos(lat2_radians) * math.sin(lon2_radians)
    z = a_weight * math.sin(lat1_radians) + b_weight * math.sin(lat2_radians)
    return math.atan2(z, math.hypot(x, y)), math.atan2(y, x)

class GreatCircleRoute(Graph):

    className = ''
    initialWayPoint = None
    finalWayPoint = None
    climbRampAngleDegrees = 0.0

    def __init__(self,
                 initialWayPoint,
                 finalWayPoint,
                 aircraft,
                 windField=None):

        ''' init base class '''
        Graph.__init__(self)
        self.className = self.__class__.__name__
        self.climbRampAngleDegrees = 8.0

        assert (isinstance(initialWayPoint, WayPoint)) and (isinstance(finalWayPoint, WayPoint))

        self.initialWayPoint = initialWayPoint
        self.finalWayPoint = finalWayPoint

        if not hasattr(aircraft, "fly"):
            raise TypeError("aircraft must provide fly()")
        self.aircraft = aircraft
        self.windField = windField or StillAirWindField()

        ''' sanity checks '''
        ptlon1 = initialWayPoint.getLongitudeDegrees()
        assert (ptlon1 >= -180.) and (ptlon1 <= 180.)

        ''' sanity checks '''
        ptlat1 = initialWayPoint.getLatitudeDegrees()
        assert (ptlat1 >= -90.0) and (ptlat1 <= 90.)

        ''' sanity checks '''
        ptlon2 = finalWayPoint.getLongitudeDegrees()
        assert  (ptlon2 >= -180.) and (ptlon2 <= 180.)

        ''' sanity checks '''
        ptlat2 = finalWayPoint.getLatitudeDegrees()
        assert (ptlat2 >= -90.0) and (ptlat2 <= 90.)

        self.ptlon1_radians = math.radians(ptlon1)
        self.ptlat1_radians = math.radians(ptlat1)
        self.ptlon2_radians = math.radians(ptlon2)
        self.ptlat2_radians = math.radians(ptlat2)


    def computeGreatCircle(self,
                           deltaTimeSeconds,
                           elapsedTimeSeconds,
                           distanceStillToFlyMeters,
                           distanceToLastFixMeters):
        ''' internally modified '''
        initialDeltaTimeSeconds = deltaTimeSeconds
        '''
        build the great circle
        '''
        distance_radians = great_circle_distance_radians(
            self.ptlat1_radians, self.ptlon1_radians,
            self.ptlat2_radians, self.ptlon2_radians,
        )
        if abs(math.pi - distance_radians) <= 1.0e-10:
            raise ValueError('great-circle path is undefined for antipodal waypoints')
        ''' 6371.009 represents the mean radius of the earth'''
        ''' shortest path distance'''
        distanceMeters = EarthMeanRadiusMeters * distance_radians
        #print self.className + ': computeGreatCircle shortest path distance= ' + str(distanceMeters) + ' meters'

        ''' init the loop index '''
        index = 0
        elapsedTimeSeconds = elapsedTimeSeconds

        #print self.className + ': initial True Air Speed= ' + str(trueAirSpeedMetersSecond) + ' meters/second'
        overflownDistanceMeters = 0.0
        ''' loop over the over-flown distance '''
        endOfSimulation = False
        if distanceMeters <= 1.0e-6:
            finalPoint = WayPoint(Name=self.finalWayPoint.getName(),
                                  LatitudeDegrees=self.finalWayPoint.getLatitudeDegrees(),
                                  LongitudeDegrees=self.finalWayPoint.getLongitudeDegrees(),
                                  AltitudeMeanSeaLevelMeters=self.initialWayPoint.getAltitudeMeanSeaLevelMeters())
            finalPoint.setElapsedTimeSeconds(elapsedTimeSeconds)
            self.addVertex(finalPoint)
            return endOfSimulation

        intermediateWayPoint = self.initialWayPoint
        altitudeMeanSeaLevelMeters = intermediateWayPoint.getAltitudeMeanSeaLevelMeters()
        while ((endOfSimulation == False) and (overflownDistanceMeters < distanceMeters)):

            ''' initialization of the loop '''
            if index == 0:
                print(self.className + ': initial way-point= {0}'.format(self.initialWayPoint))
                intermediateWayPoint = self.initialWayPoint

            if self.aircraft.isCruiseSpeedReached():
                ''' speed up the computation => step = 10 seconds '''
                deltaTimeSeconds = 10.0
            else:
                deltaTimeSeconds = initialDeltaTimeSeconds

            remainingDistanceMeters = distanceMeters - overflownDistanceMeters
            currentSpeedMetersSecond = self.aircraft.getCurrentTrueAirSpeedMetersSecond()
            targetTrackDegrees = intermediateWayPoint.getBearingDegreesTo(self.finalWayPoint)
            wind_field = getattr(self, "windField", None) or StillAirWindField()
            wind = wind_field.windAt(
                altitudeMeanSeaLevelMeters, intermediateWayPoint.getLatitudeDegrees(),
                intermediateWayPoint.getLongitudeDegrees(), elapsedTimeSeconds)
            trackSolution = GroundSpeed(wind).solveForTrack(
                currentSpeedMetersSecond, targetTrackDegrees)
            deltaTimeSeconds = min(
                deltaTimeSeconds, remainingDistanceMeters / trackSolution.groundSpeedMetersPerSecond)

            ''' fly => increase in true air speed '''
            endOfSimulation, deltaDistanceMeters , altitudeMeanSeaLevelMeters = self.aircraft.fly(
                                                                    elapsedTimeSeconds = elapsedTimeSeconds,
                                                                    deltaTimeSeconds = deltaTimeSeconds,
                                                                    distanceStillToFlyMeters = distanceStillToFlyMeters,
                                                                    currentPosition = intermediateWayPoint,
                                                                    distanceToLastFixMeters = distanceToLastFixMeters,
                                                                    wind = wind,
                                                                    targetTrackDegrees = targetTrackDegrees,
                                                                    maximumGroundDistanceMeters = remainingDistanceMeters)
            #print self.className + ': True AirSpeed= ' + str(trueAirSpeedMetersSecond) + ' meters/second'
            effectiveDeltaTimeSeconds = getattr(
                self.aircraft, "lastFlyDeltaTimeSeconds", deltaTimeSeconds)
            if deltaDistanceMeters < -1.0e-9:
                raise RuntimeError("aircraft returned a negative ground-distance step")
            # New integrators commit the bounded step atomically and expose its effective
            # duration. Legacy/custom aircraft are clipped for backwards compatibility.
            if (deltaDistanceMeters > remainingDistanceMeters + 1.0e-6 and
                    hasattr(self.aircraft, "lastFlyDeltaTimeSeconds")):
                raise RuntimeError("aircraft violated the ground-distance step bound")
            deltaDistanceMeters = min(max(0.0, deltaDistanceMeters), remainingDistanceMeters)

            ''' cumulated  over-flown distance '''
            overflownDistanceMeters += deltaDistanceMeters
            distanceStillToFlyMeters = max(0.0, distanceStillToFlyMeters - deltaDistanceMeters)
            distanceToLastFixMeters = max(0.0, distanceToLastFixMeters - deltaDistanceMeters)
            fprime = min(1.0, overflownDistanceMeters / distanceMeters)

            #print self.className + ': altitude= ' + str(altitudeMeanSeaLevelMeters) + ' meters'

            ''' fprime is expressed as a fraction along the route from point 1 to point 2 '''
            newLatitudeRadians, newLongitudeRadians = interpolate_great_circle(
                self.ptlat1_radians, self.ptlon1_radians,
                self.ptlat2_radians, self.ptlon2_radians, fprime,
            )

            newlat_degrees = math.degrees(newLatitudeRadians)
            newlon_degrees = math.degrees(newLongitudeRadians)

            #name = 'gc-pt-{0}-{1:.2f}-Nm'.format(index, overflownDistanceMeters*Meter2NauticalMiles)
            name = ''
            ''' new way point is built with an altitude  '''
            newWayPoint = WayPoint(Name = name,
                                   LatitudeDegrees = newlat_degrees,
                                   LongitudeDegrees = newlon_degrees,
                                   AltitudeMeanSeaLevelMeters = altitudeMeanSeaLevelMeters)

            ''' update new point '''
            elapsedTimeSeconds += effectiveDeltaTimeSeconds
            newWayPoint.setElapsedTimeSeconds(elapsedTimeSeconds)

            ''' build the route '''
            self.addVertex(newWayPoint)
            ''' set new intermediate way-point '''
            intermediateWayPoint = newWayPoint
            ''' increment index needed when adding vertex '''
            index += 1

        ''' rename the final way point '''
        intermediateWayPoint.setName(self.finalWayPoint.getName())
#         minutes, seconds = divmod(elapsedTimeSeconds, 60)
#         strMsg = ': passing way-point: {0} ... altitude= {1:.2f} feet ... distance= {2:.2f} nautics ... elapsed time= {3:.2f} sec ... elapsed time= {4} min {5} sec'.format(
#                                                     self.finalWayPoint.getName(),
#                                                     altitudeMeanSeaLevelMeters * Meter2Feet,
#                                                     self.computeLengthMeters()* Meter2NauticalMiles,
#                                                     elapsedTimeSeconds, int(minutes), int(seconds))
#         print self.className + strMsg
        print(self.className + ': final way-point= {0}'.format(intermediateWayPoint))
        return endOfSimulation


def mainOne():

    print('==================== departure airport ==================== '+ time.strftime("%c"))
    CharlesDeGaulle = airportsDB.getAirportFromICAOCode('LFPG')
    print(CharlesDeGaulle)

#     MarseilleMarignane = airportsDB.getAirportFromICAOCode('LFML')
#     print MarseilleMarignane

    print('==================== arrival airport ==================== '+ time.strftime("%c"))

    JohnFiztgeraldKennedy = airportsDB.getAirportFromICAOCode('KJFK')
    print(JohnFiztgeraldKennedy)

    print('==================== Great Circle ==================== '+ time.strftime("%c"))

    elapsedTimeSeconds = 0.0
    acA320.setCurrentAltitudeSeaLevelMeters(elapsedTimeSeconds, 0.0)
    acA320.setTrueAirSpeedMetersSecond(elapsedTimeSeconds, 70.0)

    try:
        greatCircle = GreatCircleRoute(initialWayPoint=CharlesDeGaulle,
                                       finalWayPoint=JohnFiztgeraldKennedy,
                                       aircraft=acA320)
        greatCircle.computeGreatCircle()
        print('main great circle length= ' + str(greatCircle.computeLengthMeters()) + ' meters')
    except Exception as e:
        print('Exception raised= {0}'.format(e))
    greatCircle.createKmlOutputFile()
    greatCircle.createXlsxOutputFile()

if __name__ == '__main__':

    t0 = time.perf_counter()
    print(" ========== Great Circle ======= time start= ", t0)
    atmosphere = Atmosphere()
    earth = Earth()

    print('==================== Great Circle ==================== '+ time.strftime("%c"))
    acBd = BadaAircraftDatabase()
    aircraftICAOcode = 'A320'
    if acBd.read():
        if ( acBd.aircraftExists(aircraftICAOcode)
             and acBd.aircraftPerformanceFileExists(acBd.getAircraftPerformanceFile(aircraftICAOcode))):

            print('==================== aircraft found  ==================== '+ time.strftime("%c"))
            acA320 =BadaAircraft(aircraftICAOcode,
                                    acBd.getAircraftPerformanceFile(aircraftICAOcode),
                                    atmosphere,
                                    earth)
            print(acA320)

    print('====================  airport database ==================== '+ time.strftime("%c"))
    airportsDB = AirportsDatabase()
    assert not(airportsDB is None)

    wayPointsDb = WayPointsDatabase()
    assert (wayPointsDb.read())

    initialWayPoint = wayPointsDb.getWayPoint('TOU')
    finalWayPoint = wayPointsDb.getWayPoint('ALIVA')
    print(initialWayPoint.getBearingDegreesTo(finalWayPoint))
    print(finalWayPoint.getBearingDegreesTo(initialWayPoint))

    ''' departure ground run => initial speed is null '''
    trueAirSpeedMetersSecond = 70.0
    elapsedTimeSeconds = 0.0
    acA320.setTrueAirSpeedMetersSecond(elapsedTimeSeconds, trueAirSpeedMetersSecond)
    acA320.setCurrentAltitudeSeaLevelMeters(elapsedTimeSeconds, 0.0)

    greatCircle = GreatCircleRoute(initialWayPoint = initialWayPoint,
                                    finalWayPoint = finalWayPoint,
                                    aircraft = acA320)
    greatCircle.computeGreatCircle()
    greatCircle.createKmlOutputFile()
    greatCircle.createXlsxOutputFile()


    ''' set start of great circle computation '''
    t0 = time.perf_counter()


    tend = time.perf_counter()
    print(" ========== Great Circle ======= duration= ", (tend-t0))

