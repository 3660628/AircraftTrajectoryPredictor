"""Atomic six-DOF closed-loop simulation orchestration."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from Home.Simulation.cancellation import CancellationToken

from .energy import ContinuousEnergyLimitError
from .events import EventDetector, SafetyEvent, interpolate_terminal, select_event
from .integrators import rk4_step
from .retention import FullStateSink, RetentionPolicy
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
    distance_m: float = 0.0
    energy_used_j: float = 0.0
    tick_count: int = 0
    output_count: int = 0
    output_samples: tuple[FullStateSample, ...] = ()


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
    retention_policy: RetentionPolicy = RetentionPolicy.OUTPUT
    full_state_sink: FullStateSink | None = None

    def run(self, initial_state, max_ticks=None, cancellation_token: CancellationToken | None = None):
        state = initial_state
        states = [state]
        output = []
        retained = []
        distance_m = 0.0
        energy_used_j = 0.0
        output_count = 0
        estimate = (
            self.estimator.update({}, 0.0, truth=state)
            if self.truth_in_loop
            else self.estimator.estimate
        )
        guidance = self.mission.guidance_target(estimate.position_enu_m)
        command = self.controller.update(estimate, guidance, self.scheduler.dt_s)
        max_ticks = max_ticks or int(self.events.max_time_s * self.scheduler.rates.base_hz) + 1
        initial_event = select_event(self.events.candidates(state, state))
        if initial_event:
            return SixDOFOutcome(tuple(states), tuple(output), initial_event.kind, False)
        try:
            return self._run_loop(
                state, states, output, retained, estimate, guidance, command, max_ticks,
                distance_m, energy_used_j, output_count, cancellation_token,
            )
        except BaseException:
            if self.full_state_sink is not None:
                self.full_state_sink.abort()
            raise

    def _run_loop(
        self, state, states, output, retained, estimate, guidance, command, max_ticks,
        distance_m, energy_used_j, output_count, cancellation_token,
    ):
        termination = "max_duration"
        for _ in range(max_ticks):
            if cancellation_token is not None:
                cancellation_token.raise_if_cancelled()
            scheduler_cp = self.scheduler.checkpoint()
            sensor_cp = self.sensors.checkpoint()
            estimator_cp = self.estimator.checkpoint()
            mission_cp = self.mission.checkpoint()
            controller_cp = self.controller.checkpoint()
            wind_cp = self.wind.checkpoint()
            snapshot = self.environment.snapshot(
                state.position_enu_m, state.time_s, self.wind.sample()
            )
            sensor_data = self.sensors.sample(
                state, snapshot, self.scheduler.tick, self.scheduler.rates.base_hz
            )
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
            except ContinuousEnergyLimitError as exc:
                proposed = state
                candidates = (
                    SafetyEvent(
                        "battery_limit",
                        state.time_s,
                        0.0,
                        details=(("reason", exc.result.reason),),
                    ),
                )
            except Exception:
                self.scheduler.rollback(scheduler_cp)
                self.sensors.rollback(sensor_cp)
                self.estimator.rollback(estimator_cp)
                self.mission.rollback(mission_cp)
                self.controller.rollback(controller_cp)
                self.wind.rollback(wind_cp)
                raise
            event = select_event(candidates)
            accepted = interpolate_terminal(state, proposed, event) if event else proposed
            # Atomic commit: all stateful processes advance only after proposal acceptance.
            previous = state
            state = accepted
            dt_s = accepted.time_s - previous.time_s
            self.wind.commit(dt_s)
            self.scheduler.advance()
            distance_m += float(
                np.linalg.norm(np.asarray(state.position_enu_m) - previous.position_enu_m)
            )
            diagnostics = getattr(self.system, "last_diagnostics", None)
            power_w = getattr(diagnostics, "battery_terminal_power_w", 0.0) or 0.0
            energy_used_j += max(0.0, float(power_w)) * dt_s
            sample = None
            if self.scheduler.due("output") or event:
                sample = FullStateSample(
                        self.scheduler.tick,
                        state,
                        estimate,
                        guidance,
                        command,
                        tuple(sensor_data.items()),
                    diagnostics,
                    event,
                )
                output.append(sample)
                output_count += 1
            full_sample = sample or FullStateSample(
                self.scheduler.tick, state, estimate, guidance, command,
                tuple(sensor_data.items()), diagnostics, event,
            )
            if self.full_state_sink is not None:
                self.full_state_sink.write(full_sample)
            if self.retention_policy is RetentionPolicy.FULL:
                retained.append(full_sample)
            if self.retention_policy is RetentionPolicy.FULL or event:
                states.append(state)
            elif len(states) == 1:
                states.append(state)
            else:
                states[-1] = state
            if event:
                termination = "max_duration" if event.kind == "max_time" else event.kind
                break
        if self.full_state_sink is not None:
            self.full_state_sink.close()
        return SixDOFOutcome(
            tuple(states), tuple(retained), termination, termination == "mission_complete",
            distance_m, energy_used_j, self.scheduler.tick, output_count, tuple(output),
        )

    def _trim(self, command, gust_enu_mps=(0, 0, 0)):
        from .system import TrimInput

        return TrimInput(command.actuator_commands, command.motor_commands, tuple(gust_enu_mps))
