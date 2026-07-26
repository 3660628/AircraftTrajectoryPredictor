"""Atomic six-DOF closed-loop simulation orchestration."""

from __future__ import annotations

from dataclasses import dataclass

from .events import EventDetector, interpolate_terminal, select_event
from .integrators import rk4_step
from .scheduler import MultiRateScheduler


@dataclass(frozen=True, slots=True)
class FullStateSample:
    tick: int
    state: object
    estimate: object
    guidance: object
    command: object
    sensors: tuple[tuple[str, object], ...]
    diagnostics: object | None = None
    event: object | None = None


@dataclass(frozen=True, slots=True)
class SixDOFOutcome:
    states: tuple[object, ...]
    full_state_samples: tuple[FullStateSample, ...]
    termination_reason: str
    completed: bool


@dataclass(slots=True)
class SixDOFSimulation:
    system: object
    layout: object
    environment: object
    wind: object
    sensors: object
    estimator: object
    mission: object
    controller: object
    events: EventDetector
    scheduler: MultiRateScheduler
    truth_in_loop: bool = False

    def run(self, initial_state, max_ticks=None):
        state = initial_state
        states = [state]
        output = []
        sensor_indices = {sensor.sensor_id: 0 for sensor in self.sensors.sensors}
        estimate = (
            self.estimator.update({}, 0.0, truth=state)
            if self.truth_in_loop
            else self.estimator.estimate
        )
        guidance = self.mission.guidance_target(estimate.position_enu_m)
        command = self.controller.update(estimate, guidance, self.scheduler.dt_s)
        max_ticks = max_ticks or int(self.events.max_time_s * self.scheduler.rates.base_hz) + 1
        termination = "max_time"
        for _ in range(max_ticks):
            scheduler_cp = self.scheduler.checkpoint()
            sensor_cp = self.sensors.checkpoint()
            estimator_cp = self.estimator.checkpoint()
            mission_cp = self.mission.checkpoint()
            controller_cp = self.controller.checkpoint()
            wind_cp = self.wind.checkpoint()
            index_cp = dict(sensor_indices)
            snapshot = self.environment.snapshot(
                state.position_enu_m, state.time_s, self.wind.sample()
            )
            sensor_data = self.scheduler.sample(
                "sensors",
                lambda: self.sensors.sample(
                    state, snapshot, sensor_indices, self.scheduler.rates.base_hz
                ),
            )
            if self.scheduler.due("sensors"):
                for sensor in self.sensors.sensors:
                    sensor_indices[sensor.sensor_id] += 1
            estimate = self.scheduler.sample(
                "estimator",
                lambda: self.estimator.update(
                    sensor_data, self.scheduler.dt_s, truth=state if self.truth_in_loop else None
                ),
            )
            guidance = self.scheduler.sample(
                "mission", lambda: self.mission.update(estimate.position_enu_m)
            )
            self.scheduler.sample("guidance", lambda: guidance)
            self.scheduler.sample(
                "position", lambda: self.controller.position_velocity(estimate, guidance)
            )
            command = self.scheduler.sample(
                "attitude",
                lambda: self.controller.rate(
                    estimate,
                    self.scheduler.dt_s,
                    self.controller.attitude(estimate),
                    command.achieved,
                ),
            )
            trim = self._trim(command, self.wind.sample())
            try:
                proposed = rk4_step(
                    state,
                    self.scheduler.dt_s,
                    self.layout,
                    lambda s: self.system.derivative(s, trim),
                )
                candidates = self.events.candidates(
                    state, proposed, mission_complete=self.mission.complete
                )
            except Exception:
                self.scheduler.rollback(scheduler_cp)
                self.sensors.rollback(sensor_cp)
                self.estimator.rollback(estimator_cp)
                self.mission.rollback(mission_cp)
                self.controller.rollback(controller_cp)
                self.wind.rollback(wind_cp)
                sensor_indices = index_cp
                raise
            event = select_event(candidates)
            accepted = interpolate_terminal(state, proposed, event) if event else proposed
            # Atomic commit: all stateful processes advance only after proposal acceptance.
            state = accepted
            self.wind.commit(accepted.time_s - states[-1].time_s)
            self.scheduler.advance()
            states.append(state)
            if self.scheduler.due("output") or event:
                output.append(
                    FullStateSample(
                        self.scheduler.tick,
                        state,
                        estimate,
                        guidance,
                        command,
                        tuple(sensor_data.items()),
                        getattr(self.system, "last_diagnostics", None),
                        event,
                    )
                )
            if event:
                termination = event.kind
                break
        return SixDOFOutcome(
            tuple(states), tuple(output), termination, termination == "mission_complete"
        )

    def _trim(self, command, gust_enu_mps=(0, 0, 0)):
        from .system import TrimInput

        return TrimInput(command.actuator_commands, command.motor_commands, tuple(gust_enu_mps))
