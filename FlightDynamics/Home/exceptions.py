"""Stable domain exceptions exposed by the trajectory predictor."""


class TrajectoryError(Exception):
    """Base class for errors that prevent a safe trajectory result."""


class DataConfigurationError(TrajectoryError):
    """Required external data was not configured correctly."""


class DataLoadError(TrajectoryError):
    """A configured data source could not be loaded."""


class RouteResolutionError(TrajectoryError):
    """A route cannot be resolved without guessing."""


class UnknownWaypointError(RouteResolutionError):
    """A route references an unknown waypoint identifier."""


class AmbiguousWaypointError(RouteResolutionError):
    """A duplicated waypoint identifier cannot be resolved uniquely."""


class RunwayNotFoundError(RouteResolutionError):
    """A requested runway does not exist at the specified airport."""


class AircraftDataError(DataConfigurationError):
    """Required BADA aircraft data is unavailable or invalid."""


class SimulationIncompleteError(TrajectoryError):
    """The simulation terminated before producing a complete trajectory."""
