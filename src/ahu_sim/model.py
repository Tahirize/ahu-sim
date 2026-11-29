"""Physical model and control of an air handling unit (AHU) serving thermal zones.

Modèle physique et régulation d'une centrale de traitement d'air (CTA) qui dessert des zones.

The model is deliberately simple and transparent: every equation is written below, in SI units.
It is meant to behave like a real constant air volume AHU (mixing box, heating coil, cooling coil,
supply fan, cascaded PI control, economiser, occupancy schedule), not to predict the energy use of
a given building. Values are simulated and must be presented as such.

Air path (all temperatures in °C, mass flows in kg/s, cp in J/(kg·K)):

    T_mix = f_oa · T_out + (1 − f_oa) · T_ret
    T_hc  = min(T_mix + v_h · Q_h,max / (m · cp), T_hw − 5)
    T_cc  = max(T_hc − v_c · Q_c,max / (m · cp), T_chw + 3)
    T_sup = T_cc + P_fan / (m · cp)              (fan motor in the air stream)

Zone i (single thermal capacity, explicit Euler):

    C_i · dT_i/dt = UA_i · (T_out − T_i) + Q_int,i + Q_sol,i + m_i · cp · (T_sup − T_i)
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta

CP_AIR = 1005.0  # J/(kg·K)
RHO_AIR = 1.2  # kg/m³


# --------------------------------------------------------------------------- parameters
@dataclass
class ZoneParams:
    """One thermal zone. Une zone thermique."""

    name: str
    area_m2: float
    ua_w_k: float
    capacity_kj_k_m2: float = 150.0
    airflow_m3h: float = 2000.0
    gain_occupied_w_m2: float = 25.0
    gain_unoccupied_w_m2: float = 3.0
    solar_peak_w: float = 1500.0
    initial_c: float = 19.0

    @property
    def capacity_j_k(self) -> float:
        return self.capacity_kj_k_m2 * 1000.0 * self.area_m2

    @property
    def mass_flow_kg_s(self) -> float:
        return self.airflow_m3h * RHO_AIR / 3600.0


@dataclass
class AhuParams:
    """Air handling unit. Centrale de traitement d'air."""

    heating_max_kw: float = 60.0
    cooling_max_kw: float = 70.0
    hot_water_c: float = 70.0
    chilled_water_c: float = 7.0
    fan_kw: float = 3.5
    min_oa: float = 0.30
    sat_min_c: float = 12.0
    sat_max_c: float = 35.0
    sat_base_c: float = 18.0
    economiser_low_limit_c: float = 5.0


@dataclass
class WeatherParams:
    """Synthetic temperate climate (annual and daily cosines plus noise). Not an official record."""

    mean_c: float = 12.5
    annual_amplitude_k: float = 8.0
    daily_amplitude_k: float = 4.0
    coldest_day_of_year: int = 15
    warmest_hour: float = 15.0
    noise_k: float = 0.3


@dataclass
class ScheduleParams:
    """Weekly schedule. Horaires hebdomadaires (0 = lundi)."""

    ahu_start: time = time(6, 30)
    ahu_stop: time = time(19, 0)
    occupancy_start: time = time(8, 0)
    occupancy_stop: time = time(18, 0)
    days: tuple[int, ...] = (0, 1, 2, 3, 4)


@dataclass
class ControlParams:
    """PI gains. Réglages des boucles PI."""

    zone_kp: float = 3.0  # K of supply setpoint per K of zone error
    zone_ti_s: float = 1800.0
    sat_kp: float = 0.025  # sequence output per K of supply error
    sat_ti_s: float = 120.0
    zone_setpoint_c: float = 21.0


def default_zones() -> list[ZoneParams]:
    return [
        ZoneParams("Bureaux nord", 200.0, 220.0, airflow_m3h=2000.0, solar_peak_w=800.0),
        ZoneParams("Bureaux sud", 200.0, 220.0, airflow_m3h=2000.0, solar_peak_w=2500.0),
        ZoneParams("Salle de reunion", 80.0, 90.0, airflow_m3h=1200.0, gain_occupied_w_m2=40.0, solar_peak_w=600.0),
    ]


# --------------------------------------------------------------------------- weather and schedule
def outdoor_temperature(t: datetime, w: WeatherParams, rng: random.Random | None = None) -> float:
    """Outdoor air temperature (°C) of the synthetic climate at time t."""
    doy = t.timetuple().tm_yday
    hour = t.hour + t.minute / 60.0 + t.second / 3600.0
    annual = -w.annual_amplitude_k * math.cos(2 * math.pi * (doy - w.coldest_day_of_year) / 365.0)
    daily = w.daily_amplitude_k * math.cos(2 * math.pi * (hour - w.warmest_hour) / 24.0)
    noise = rng.gauss(0.0, w.noise_k) if (rng and w.noise_k > 0) else 0.0
    return w.mean_c + annual + daily + noise


def solar_fraction(t: datetime) -> float:
    """Simple daytime bell between 07:00 and 19:00 (0 at night, 1 at 13:00)."""
    hour = t.hour + t.minute / 60.0
    if hour <= 7.0 or hour >= 19.0:
        return 0.0
    return math.sin(math.pi * (hour - 7.0) / 12.0)


def in_window(t: datetime, start: time, stop: time, days: tuple[int, ...]) -> bool:
    return t.weekday() in days and start <= t.time() < stop


# --------------------------------------------------------------------------- control
@dataclass
class PI:
    """Proportional-integral controller with clamping anti-windup."""

    kp: float
    ti_s: float
    lo: float
    hi: float
    integral: float = 0.0

    def step(self, error: float, dt: float, bias: float = 0.0) -> float:
        p = self.kp * error
        candidate = self.integral + self.kp * error * dt / self.ti_s
        out = bias + p + candidate
        if self.lo <= out <= self.hi:
            self.integral = candidate
        return min(self.hi, max(self.lo, bias + p + self.integral))

    def reset(self) -> None:
        self.integral = 0.0


def sequence(u: float, min_oa: float, economiser: bool) -> tuple[float, float, float]:
    """Split-range sequence of the supply air loop.

    u in [−1, 1]. u ≥ 0: heating valve = u, outdoor air damper at minimum.
    u < 0: with economiser, damper opens from minimum to 100 % on the first half, then the cooling
    valve opens on the second half; without economiser, cooling valve = −u.
    Returns (outdoor air damper, heating valve, cooling valve), each in [0, 1].
    """
    if u >= 0:
        return min_oa, min(1.0, u), 0.0
    d = -u
    if economiser:
        damper = min_oa + (1.0 - min_oa) * min(1.0, 2.0 * d)
        return damper, 0.0, max(0.0, min(1.0, 2.0 * d - 1.0))
    return min_oa, 0.0, min(1.0, d)


# --------------------------------------------------------------------------- state
@dataclass
class State:
    """Everything a sensor or a meter can see, true values (before sensor faults)."""

    t: datetime
    oat: float = 5.0
    rat: float = 20.0
    mat: float = 20.0
    sat: float = 20.0
    sat_sp: float = 18.0
    zone_t: list[float] = field(default_factory=list)
    oa_damper: float = 0.0
    heating_valve: float = 0.0
    cooling_valve: float = 0.0
    fan_cmd: bool = False
    fan_status: bool = False
    fan_speed: float = 0.0
    fan_kw: float = 0.0
    heating_kw: float = 0.0
    cooling_kw: float = 0.0
    e_fan_kwh: float = 0.0
    e_heat_kwh: float = 0.0
    e_cool_kwh: float = 0.0
    occupied: bool = False
    ahu_scheduled: bool = False
