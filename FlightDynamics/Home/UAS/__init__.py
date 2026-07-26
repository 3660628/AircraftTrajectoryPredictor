"""Independent research/teaching UAS simulation toolkit (local ENU, SI units)."""

from .atmosphere import GaussMarkovGust, StaticEnvironment
from .battery import CoulombOcvBattery
from .contracts import Energy, Environment, Guidance, Mission, Propulsion, VehicleModel, VehicleStep
from .core import BatteryState, ControlCommand, EnvironmentSample, Vector3, VehicleState
from .mission import DirectToGuidance, WaypointGuidance, WaypointMission
from .propulsion import ElectricPropulsion
from .runner import RunnerConfig, TerminationReason, UASResult, UASRunner
from .safety import BoxGeofence, Corridor, CylinderObstacle, segment_point_distance
from .SixDOF.registry import create_model, registered_dynamics
from .terrain import FlatTerrain, GridTerrain
from .vehicles import FixedWing3DOF, Multirotor3DOF

__all__ = [
    "BatteryState",
    "BoxGeofence",
    "ControlCommand",
    "Corridor",
    "CoulombOcvBattery",
    "CylinderObstacle",
    "DirectToGuidance",
    "ElectricPropulsion",
    "Energy",
    "Environment",
    "EnvironmentSample",
    "FixedWing3DOF",
    "FlatTerrain",
    "GaussMarkovGust",
    "GridTerrain",
    "Guidance",
    "Mission",
    "Multirotor3DOF",
    "Propulsion",
    "RunnerConfig",
    "StaticEnvironment",
    "TerminationReason",
    "UASResult",
    "UASRunner",
    "VehicleModel",
    "VehicleState",
    "VehicleStep",
    "Vector3",
    "WaypointGuidance",
    "WaypointMission",
    "create_model",
    "registered_dynamics",
    "segment_point_distance",
]
