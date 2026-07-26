'''
Created on 23 mai 2015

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


this class is responsible for reading the synonym file
The SYNONYM file provided by BADA contains the set of aircraft ICAO code and the prefix to fetch its OPF (Performance file)
this class is aware of the synonym file structure

'''
import os
import re
import time
import unittest
from pathlib import Path

from Home.exceptions import AircraftDataError

BADA_DIRECTORY_ENV = "AIRCRAFT_TRAJECTORY_BADA_DIR"

class BadaSynonymAircraft(object):
    '''
    this class stores the data provided in the synonym file for one aircraft
    '''
    def __init__(self,
                 aircraftICAOcode ,
                 aircraftFullName ,
                 OPFfilePrefix ,
                 useSynonym):

        self.className = self.__class__.__name__
        self.aircraftICAOcode = aircraftICAOcode
        self.aircraftFullName = aircraftFullName
        self.OPFfilePrefix = OPFfilePrefix
        self.useSynonym = useSynonym

    def getICAOcode(self):
        return self.aircraftICAOcode

    def getAircraftFullName(self):
        return self.aircraftFullName

    def getAircraftOPFfilePrefix(self):
        return self.OPFfilePrefix




class BadaAircraftDatabase(object):
    ''' this class is responsible for reading the synonym file '''


    def __init__(self, bada_dir=None):
        self.className = self.__class__.__name__
        self.OPFfileExtension = ".OPF"
        configured = bada_dir if bada_dir is not None else os.environ.get(BADA_DIRECTORY_ENV)
        if not configured:
            raise AircraftDataError(
                f"BADA data directory is required; pass bada_dir or set {BADA_DIRECTORY_ENV}"
            )
        root = Path(configured).expanduser().resolve()
        if not root.is_dir():
            raise AircraftDataError(f"BADA data directory does not exist: {root}")
        synonym = root / "SYNONYM.NEW"
        aircraft_dir = root
        if not synonym.is_file() and (root / "BadaAircraftPerformance" / "SYNONYM.NEW").is_file():
            synonym = root / "BadaAircraftPerformance" / "SYNONYM.NEW"
        if (root / "Bada381DataFiles").is_dir():
            aircraft_dir = root / "Bada381DataFiles"
        elif (root.parent / "Bada381DataFiles").is_dir():
            aircraft_dir = root.parent / "Bada381DataFiles"
        if not synonym.is_file():
            raise AircraftDataError(f"BADA synonym file not found below: {root}")
        if not aircraft_dir.is_dir():
            raise AircraftDataError(f"BADA aircraft files directory not found below: {root}")
        self.FilesFolder = os.fspath(synonym.parent)
        self.BadaSynonymFilePath = os.fspath(synonym)
        self.aircraftFilesFolder = os.fspath(aircraft_dir)
        self.aircraftDict = {}

    def exists(self):
        return os.path.exists(self.BadaSynonymFilePath) and os.path.isfile(self.BadaSynonymFilePath)

    def getSynonymFilePath(self):
        return self.BadaSynonymFilePath

    def read(self):
        print(self.className + ': opening file= ', self.BadaSynonymFilePath)
        try:
            f = open(self.BadaSynonymFilePath, "r")
            for line in f:
                line = line.strip()
                useSynonym = False
                if str(line).startswith('CD'):
                    #print self.className + ' line= {0}'.format(line)
                    itemIndex = 0
                    aircraftFullName = ''
                    aircraftICAOcode = ''
                    for item in str(line).split():
                        ''' second item 0..1..2 is the aircraft ICAO code '''
                        if itemIndex == 1:
                            if str(item).strip() == '-':
                                #print self.className +' : has main OPF file'
                                useSynonym = False
                            elif str(item).strip() == '*':
                                #print self.className +' : use synonym OPF file'
                                useSynonym = True

                        if itemIndex == 2:
                            ''' second item is the ICAO code '''
                            aircraftICAOcode = str(item).strip()
                            #print self.className + ': aircraft ICAO code= {0}'.format(aircraftICAOcode)

                        if (item.endswith('_')):
                            break

                        elif itemIndex > 3:
                            aircraftFullName += '-' + item

                        elif itemIndex > 2:
                            aircraftFullName += item

                        itemIndex += 1
                    OPFfilePrefix = str(str(line).split()[-3])
                    if not re.fullmatch(r"[A-Z0-9_]{1,16}", OPFfilePrefix):
                        raise AircraftDataError(
                            f"invalid OPF prefix {OPFfilePrefix!r} for {aircraftICAOcode}"
                        )
                    #print self.className + ': OPF file prefix= {0}'.format(OPFfilePrefix)
                    ''' situation after the item finishing with two underscores __ '''
                    if aircraftICAOcode in self.aircraftDict:
                        print(self.className + ': aircraft ICAO code already in Database')
                    else:
                        self.aircraftDict[aircraftICAOcode] = BadaSynonymAircraft(aircraftICAOcode = aircraftICAOcode,
                                                                        aircraftFullName = aircraftFullName,
                                                                        OPFfilePrefix = OPFfilePrefix,
                                                                        useSynonym = useSynonym)
            f.close()
            print(self.className + ': number of aircrafts in db= {0}'.format(len(self.aircraftDict)))
            return True
        except Exception as e:
            raise AircraftDataError(self.className + ': error= {0} while reading= {1} '.format(e, self.BadaSynonymFilePath))
        return False


    def aircraftExists(self, aircraftICAOcode):
        aircraftICAOcode = str(aircraftICAOcode).upper()
        print(self.className + ': aircraft= {0} exists= {1}'.format(aircraftICAOcode,
                                                                    aircraftICAOcode in self.aircraftDict))
        return aircraftICAOcode in self.aircraftDict


    def getAircraftFullName(self, aircraftICAOcode):
        aircraftICAOcode = str(aircraftICAOcode).upper()
        if aircraftICAOcode in self.aircraftDict:
            ac = self.aircraftDict[aircraftICAOcode]
            return ac.getAircraftFullName()
        else:
            return ''


    def getAircraftPerformanceFile(self, aircraftICAOcode):
        aircraftICAOcode = str(aircraftICAOcode).upper()
        if aircraftICAOcode in self.aircraftDict:
            ac = self.aircraftDict[aircraftICAOcode]
            OPFfilePrefix = ac.getAircraftOPFfilePrefix()
            root = Path(self.aircraftFilesFolder).resolve()
            filePath = (root / f"{OPFfilePrefix}{self.OPFfileExtension}").resolve()
            if not filePath.is_relative_to(root):
                raise AircraftDataError(f"OPF path escapes configured BADA directory: {filePath}")
            return os.fspath(filePath)

        return ''


    def getAircraftAirlineProcedureFile(self, aircraftICAOcode):
        """Return only the APF paired beside the selected OPF; never search elsewhere."""
        opf_path = self.getAircraftPerformanceFile(aircraftICAOcode)
        if not opf_path:
            return ''
        root = Path(self.aircraftFilesFolder).resolve()
        apf_path = Path(opf_path).with_suffix(".APF").resolve()
        if not apf_path.is_relative_to(root):
            raise AircraftDataError(f"APF path escapes configured BADA directory: {apf_path}")
        return os.fspath(apf_path)


    def aircraftPerformanceFileExists(self, aircraftICAOcode):
        ''' checks that the performance file OPF exists in its specific folder '''
        aircraftICAOcode = str(aircraftICAOcode).upper()
        if aircraftICAOcode in self.aircraftDict:
            print(self.className + ': aircraft= {0} - found in database'.format(aircraftICAOcode))
            filePath = self.getAircraftPerformanceFile(aircraftICAOcode)
            print(self.className + ': aircraft= {0} - OPF file= {1} - exists= {2}'.format(aircraftICAOcode,
                                                                                          filePath,
                                                                                          os.path.exists(filePath)))
            return os.path.exists(filePath) and os.path.isfile(filePath)

        return False


class TestMethods(unittest.TestCase):
#============================================
    def test_upper(self):

        t0 = time.perf_counter()
        print('=================================')
        acBd = BadaAircraftDatabase()
        print('file= {0} - exists= {1}'.format(acBd.getSynonymFilePath(), acBd.exists()))

        t1 = time.perf_counter()
        print('duration= {0} seconds'.format(t1-t0))

        print('=================================')
        readReturn = acBd.read()
        print('file= {0} - read= {1}'.format(acBd.getSynonymFilePath(), readReturn ))

        t2 = time.perf_counter()
        print('duration= {0} seconds'.format(t2-t1))
        print('=================================')

        print(acBd.getAircraftFullName('A320'))

        print('=================================')
        print('aircraft= {0} - exists= {1}'.format('A320', acBd.aircraftPerformanceFileExists('A320')))

        print('=================================')
        print(acBd.getAircraftPerformanceFile('A320'))

        for acICAOcode in ['A10', 'b737', 'A320', 'B747', 'F50', 'B741', 'B742', 'B743', 'A319', 'CL73']:
            print("=================================")
            print("aircraft= ", acICAOcode)
            print("=================================")
            print('aircraft= {0} exists= {1}'.format(acICAOcode, acBd.aircraftExists(acICAOcode)))
            if acBd.aircraftExists(acICAOcode):
                print('aircraft= {0} performance file= {1}'.format(acICAOcode, acBd.getAircraftPerformanceFile(acICAOcode)))
                print('aircraft= {0} full name= {1}'.format(acICAOcode, acBd.getAircraftFullName(acICAOcode)))
                print(acBd.getAircraftPerformanceFile(acICAOcode))


        assert (True)


if __name__ == '__main__':
    unittest.main()