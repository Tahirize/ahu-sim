"""Simulation engine: time stepping, controllers, overrides, faults and sensors.

Moteur de simulation : pas de temps, régulations, forçages, défauts et capteurs.
"""
from __future__ import annotations

import math
import random
from datetime import datetime, timedelta

from .faults import FaultSchedule
from .model import (
    CP_AIR,
    PI,
    AhuParams,
    ControlParams,
    ScheduleParams,
    State,
    WeatherParams,
    ZoneParams,
    default_zones,
    in_window,
    outdoor_temperature,
    sequence,
    solar_fraction,
)

MAX_SUBSTEP_S = 10.0
COIL_TAU_S = 90.0
MODE_AUTO, MODE_ON, MODE_OFF = 1, 2, 3
OVERRIDABLE = ("OA_DMPR", "HC_VLV", "CC_VLV", "SF_CMD")


class Simulator:
    """A constant air volume AHU and its zones, stepped in simulated time."""

    def __init__(
        self,
        start: datetime,
        zones: list[ZoneParams] | None = None,
        ahu: AhuParams | None = None,
        weather: WeatherParams | None = None,
        schedule: ScheduleParams | None = None,
        control: ControlParams | None = None,
        faults: FaultSchedule | None = None,
        seed: int = 0,
        sensor_noise_k: float = 0.05,
    ) -> None:
        self.zones = zones or default_zones()
        self.ahu = ahu or AhuParams()
        self.weather = weather or WeatherParams()
        self.schedule = schedule or ScheduleParams()
        self.control = control or ControlParams()
        self.faults = faults or FaultSchedule()
        self.rng = random.Random(seed)
        self.sensor_noise_k = sensor_noise_k

        self.zone_setpoint = self.control.zone_setpoint_c
        self.min_oa = self.ahu.min_oa
        self.mode = MODE_AUTO
        self.overrides: dict[str, tuple[float, str]] = {}
        self.controller_output: dict[str, float] = {k: 0.0 for k in OVERRIDABLE}

        a = self.ahu
        self.zone_pi = PI(self.control.zone_kp, self.control.zone_ti_s, a.sat_min_c - a.sat_base_c, a.sat_max_c - a.sat_base_c)
        self.sat_pi = PI(self.control.sat_kp, self.control.sat_ti_s, -1.0, 1.0)

        self._oat_noise = 0.0
        t0 = start.replace(microsecond=0)
        oat = outdoor_temperature(t0, self.weather)
        z0 = [z.initial_c for z in self.zones]
        local = sum(z0) / len(z0)
        self.state = State(t=t0, oat=oat, rat=local, mat=local, sat=local, sat_sp=a.sat_base_c, zone_t=z0)
        self._t_hc = self._t_cc = local
        self.measured: dict[str, float] = {}
        self._measure()

    # ------------------------------------------------------------------ public API
    @property
    def time(self) -> datetime:
        return self.state.t

    def step(self, seconds: float) -> None:
        """Advance the simulation by `seconds` of simulated time, in sub-steps of at most 10 s."""
        if seconds <= 0:
            return
        n = max(1, math.ceil(seconds / MAX_SUBSTEP_S))
        dt = seconds / n
        for _ in range(n):
            self._substep(dt)

    def run_until(self, t: datetime) -> None:
        remaining = (t - self.state.t).total_seconds()
        if remaining > 0:
            self.step(remaining)

    def set_override(self, name: str, value: float | None, source: str = "api") -> None:
        """Force an output (forçage). value None releases the override set by the same source."""
        if name not in OVERRIDABLE:
            raise KeyError(f"{name} cannot be overridden; overridable: {', '.join(OVERRIDABLE)}")
        if value is None:
            if name in self.overrides and self.overrides[name][1] == source:
                del self.overrides[name]
            return
        lo, hi = (0.0, 1.0)
        self.overrides[name] = (min(hi, max(lo, float(value))), source)

    def effective_output(self, name: str) -> float:
        if name in self.overrides:
            return self.overrides[name][0]
        return self.controller_output[name]

    def fault_label(self) -> str:
        return self.faults.label(self.state.t)

    # ------------------------------------------------------------------ internals
    def _substep(self, dt: float) -> None:
        s, a, c = self.state, self.ahu, self.control
        t = s.t
        f = self.faults

        # weather: deterministic profile plus slow noise (first order, one hour)
        alpha = math.exp(-dt / 3600.0)
        self._oat_noise = alpha * self._oat_noise + math.sqrt(1 - alpha * alpha) * self.rng.gauss(0.0, self.weather.noise_k)
        s.oat = outdoor_temperature(t, self.weather) + self._oat_noise

        sch = self.schedule
        s.occupied = in_window(t, sch.occupancy_start, sch.occupancy_stop, sch.days)
        s.ahu_scheduled = in_window(t, sch.ahu_start, sch.ahu_stop, sch.days)
        scheduled = s.ahu_scheduled or f.get(t, "schedule_override") is not None
        run = {MODE_AUTO: scheduled, MODE_ON: True, MODE_OFF: False}[self.mode]

        # controllers read the sensors, as a real controller does
        m = self.measured
        if run:
            zone_avg = sum(m[f"ZN{i + 1}_T"] for i in range(len(self.zones))) / len(self.zones)
            offset = self.zone_pi.step(self.zone_setpoint - zone_avg, dt)
            s.sat_sp = min(a.sat_max_c, max(a.sat_min_c, a.sat_base_c + offset))
            u = self.sat_pi.step(s.sat_sp - m["SAT"], dt)
            econ = a.economiser_low_limit_c < m["OAT"] < m["RAT"] - 1.0
            damper_cmd, hv_cmd, cv_cmd = sequence(u, self.min_oa, econ)
            fan_cmd = 1.0
        else:
            self.zone_pi.reset()
            self.sat_pi.reset()
            s.sat_sp = a.sat_base_c
            damper_cmd = hv_cmd = cv_cmd = fan_cmd = 0.0
        self.controller_output.update({"OA_DMPR": damper_cmd, "HC_VLV": hv_cmd, "CC_VLV": cv_cmd, "SF_CMD": fan_cmd})

        # outputs after overrides, then after actuator faults
        damper = self.effective_output("OA_DMPR")
        hv = self.effective_output("HC_VLV")
        cv = self.effective_output("CC_VLV")
        fan_cmd_on = self.effective_output("SF_CMD") >= 0.5
        s.oa_damper, s.heating_valve, s.cooling_valve, s.fan_cmd = damper, hv, cv, fan_cmd_on
        if (x := f.get(t, "oa_damper_stuck")) is not None:
            damper = x.p("position")
        if (x := f.get(t, "heating_valve_leak")) is not None:
            hv = max(hv, x.p("leak"))
        if (x := f.get(t, "heating_valve_stuck")) is not None:
            hv = x.p("position")
        if (x := f.get(t, "cooling_valve_stuck")) is not None:
            cv = x.p("position")
        fan_running = fan_cmd_on and f.get(t, "fan_failure") is None
        s.fan_status = fan_running
        s.fan_speed = 1.0 if fan_running else 0.0

        # air path
        flows = [z.mass_flow_kg_s * s.fan_speed for z in self.zones]
        mflow = sum(flows)
        if mflow > 0:
            s.rat = sum(fl * tz for fl, tz in zip(flows, s.zone_t)) / mflow
            s.mat = damper * s.oat + (1.0 - damper) * s.rat
            # coils respond with a first order lag (water side and metal mass, 90 s)
            k = 1.0 - math.exp(-dt / COIL_TAU_S)
            hc_target = max(s.mat, min(s.mat + hv * a.heating_max_kw * 1000.0 / (mflow * CP_AIR), a.hot_water_c - 5.0))
            self._t_hc += (hc_target - self._t_hc) * k
            cc_target = min(self._t_hc, max(self._t_hc - cv * a.cooling_max_kw * 1000.0 / (mflow * CP_AIR), a.chilled_water_c + 3.0))
            self._t_cc += (cc_target - self._t_cc) * k
            p_fan = a.fan_kw * 1000.0 * s.fan_speed ** 3
            s.heating_kw = max(0.0, mflow * CP_AIR * (self._t_hc - s.mat) / 1000.0)
            s.cooling_kw = max(0.0, mflow * CP_AIR * (self._t_hc - self._t_cc) / 1000.0)
            s.sat = self._t_cc + p_fan / (mflow * CP_AIR)
            s.fan_kw = p_fan / 1000.0
        else:
            # no air flow: the air inside the unit relaxes towards plant room temperature (15 min)
            local = s.oat + 0.7 * (sum(s.zone_t) / len(s.zone_t) - s.oat)
            k = 1.0 - math.exp(-dt / 900.0)
            s.rat += (sum(s.zone_t) / len(s.zone_t) - s.rat) * k
            s.mat += (local - s.mat) * k
            s.sat += (local - s.sat) * k
            self._t_hc += (local - self._t_hc) * k
            self._t_cc += (local - self._t_cc) * k
            s.heating_kw = s.cooling_kw = s.fan_kw = 0.0

        # zones
        sol = solar_fraction(t)
        for i, z in enumerate(self.zones):
            gain = (z.gain_occupied_w_m2 if s.occupied else z.gain_unoccupied_w_m2) * z.area_m2 + z.solar_peak_w * sol
            q = z.ua_w_k * (s.oat - s.zone_t[i]) + gain + flows[i] * CP_AIR * (s.sat - s.zone_t[i])
            s.zone_t[i] += q * dt / z.capacity_j_k

        # meters (kWh)
        s.e_fan_kwh += s.fan_kw * dt / 3600.0
        s.e_heat_kwh += s.heating_kw * dt / 3600.0
        s.e_cool_kwh += s.cooling_kw * dt / 3600.0

        s.t = t + timedelta(seconds=dt)
        self._measure()

    def _noise(self) -> float:
        return self.rng.gauss(0.0, self.sensor_noise_k) if self.sensor_noise_k > 0 else 0.0

    def _measure(self) -> None:
        """Sensor readings: true value, plus sensor faults, plus noise."""
        s, f, t = self.state, self.faults, self.state.t
        sat_bias = f.get(t, "sat_sensor_bias")
        oat_bias = f.get(t, "oat_sensor_bias")
        m = {
            "OAT": s.oat + (oat_bias.p("bias_k") if oat_bias else 0.0) + self._noise(),
            "RAT": s.rat + self._noise(),
            "MAT": s.mat + self._noise(),
            "SAT": s.sat + (sat_bias.p("bias_k") if sat_bias else 0.0) + self._noise(),
        }
        drift = f.get(t, "zone_sensor_drift")
        for i, tz in enumerate(s.zone_t):
            extra = 0.0
            if drift and int(drift.p("zone")) == i + 1:
                extra = drift.p("rate_k_per_day") * (t - drift.start).total_seconds() / 86400.0
            m[f"ZN{i + 1}_T"] = tz + extra + self._noise()
        self.measured = m

    def true_values(self) -> dict[str, float]:
        s = self.state
        out = {"OAT_TRUE": s.oat, "SAT_TRUE": s.sat}
        for i, tz in enumerate(s.zone_t):
            out[f"ZN{i + 1}_T_TRUE"] = tz
        return out
