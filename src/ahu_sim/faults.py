"""Fault catalogue and fault schedule. Catalogue des défauts et calendrier des défauts.

Each fault changes the physics or a sensor, never the label of a point: a supervisor reading the
points sees symptoms, not the cause. The cause is written only to the `fault` column of a dataset.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

# id: (French label, English label, parameters with defaults)
CATALOGUE: dict[str, tuple[str, str, dict[str, float]]] = {
    "oa_damper_stuck": ("Registre d'air neuf bloqué", "Outdoor air damper stuck", {"position": 1.0}),
    "heating_valve_leak": ("Vanne de batterie chaude qui fuit", "Heating valve leaking", {"leak": 0.25}),
    "heating_valve_stuck": ("Vanne de batterie chaude bloquée", "Heating valve stuck", {"position": 0.5}),
    "cooling_valve_stuck": ("Vanne de batterie froide bloquée", "Cooling valve stuck", {"position": 0.5}),
    "sat_sensor_bias": ("Sonde de soufflage décalée", "Supply air temperature sensor bias", {"bias_k": 3.0}),
    "oat_sensor_bias": ("Sonde extérieure décalée", "Outdoor air temperature sensor bias", {"bias_k": -4.0}),
    "zone_sensor_drift": ("Sonde d'ambiance qui dérive", "Zone temperature sensor drift", {"zone": 1.0, "rate_k_per_day": 0.5}),
    "fan_failure": ("Ventilateur de soufflage arrêté malgré la commande", "Supply fan failure", {}),
    "schedule_override": ("Marche forcée oubliée hors horaires", "Schedule override left on", {}),
}


@dataclass
class Fault:
    id: str
    start: datetime
    end: datetime | None = None
    params: dict[str, float] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.id not in CATALOGUE:
            raise ValueError(f"unknown fault {self.id!r}; known: {', '.join(CATALOGUE)}")
        merged = dict(CATALOGUE[self.id][2])
        unknown = set(self.params) - set(merged)
        if unknown:
            raise ValueError(f"fault {self.id!r}: unknown parameter(s) {', '.join(sorted(unknown))}")
        merged.update({k: float(v) for k, v in self.params.items()})
        self.params = merged
        if self.end is not None and self.end <= self.start:
            raise ValueError(f"fault {self.id!r}: end must be after start")

    def active(self, t: datetime) -> bool:
        return self.start <= t and (self.end is None or t < self.end)

    def p(self, name: str) -> float:
        return self.params[name]


class FaultSchedule:
    """The faults of a scenario, queried at each time step."""

    def __init__(self, faults: list[Fault] | None = None) -> None:
        self.faults = list(faults or [])

    def active(self, t: datetime) -> list[Fault]:
        return [f for f in self.faults if f.active(t)]

    def label(self, t: datetime) -> str:
        ids = sorted({f.id for f in self.active(t)})
        return "+".join(ids) if ids else "none"

    def get(self, t: datetime, fault_id: str) -> Fault | None:
        for f in self.active(t):
            if f.id == fault_id:
                return f
        return None
