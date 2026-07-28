"""Pure facade policies for legacy civil phase orchestration."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class FlightPhasePlan:
    departure: bool
    simulated_arrival: bool
    arrival: bool


def plan_flight_phases(*, domestic: bool, outbound: bool, inbound: bool) -> FlightPhasePlan:
    return FlightPhasePlan(
        departure=domestic or outbound,
        simulated_arrival=domestic or inbound,
        arrival=domestic or inbound,
    )


def configuration_transition(current: str, target: str) -> str | None:
    if current == target:
        return None
    return target
