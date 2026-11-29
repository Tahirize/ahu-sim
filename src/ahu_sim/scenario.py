"""Scenario files (TOML). Fichiers de scénario.

    [simulation]
    start = 2026-01-05T00:00:00
    days = 14
    step_s = 300          # dataset sampling period
    seed = 42

    [weather]             # synthetic climate, every key optional
    mean_c = 12.5

    [schedule]
    ahu_start = "06:30"
    ahu_stop = "19:00"
    occupancy_start = "08:00"
    occupancy_stop = "18:00"
    days = [0, 1, 2, 3, 4]   # 0 = Monday

    [control]
    zone_setpoint_c = 21.0

    [[fault]]
    id = "oa_damper_stuck"
    start = 2026-01-07T00:00:00
    end = 2026-01-09T00:00:00
    position = 1.0
"""
from __future__ import annotations

import sys
from dataclasses import dataclass, field, fields
from datetime import datetime, time
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib

from .faults import Fault, FaultSchedule
from .model import AhuParams, ControlParams, ScheduleParams, WeatherParams, ZoneParams, default_zones
from .simulator import Simulator

DEFAULT_START = datetime(2026, 1, 5, 0, 0, 0)  # a Monday


@dataclass
class Scenario:
    start: datetime = DEFAULT_START
    days: float = 7.0
    step_s: int = 300
    seed: int = 0
    weather: WeatherParams = field(default_factory=WeatherParams)
    schedule: ScheduleParams = field(default_factory=ScheduleParams)
    control: ControlParams = field(default_factory=ControlParams)
    ahu: AhuParams = field(default_factory=AhuParams)
    zones: list[ZoneParams] = field(default_factory=default_zones)
    faults: list[Fault] = field(default_factory=list)

    def simulator(self) -> Simulator:
        return Simulator(self.start, zones=self.zones, ahu=self.ahu, weather=self.weather, schedule=self.schedule,
                         control=self.control, faults=FaultSchedule(self.faults), seed=self.seed)


def _hhmm(v: str | time) -> time:
    if isinstance(v, time):
        return v
    h, m = str(v).split(":")
    return time(int(h), int(m))


def _apply(obj: object, values: dict, section: str) -> None:
    names = {f.name for f in fields(obj)}  # type: ignore[arg-type]
    for k, v in values.items():
        if k not in names:
            raise ValueError(f"[{section}] unknown key {k!r}; known: {', '.join(sorted(names))}")
        setattr(obj, k, v)


def load(path: str | Path) -> Scenario:
    data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    return from_dict(data)


def from_dict(data: dict) -> Scenario:
    sc = Scenario()
    sim = data.get("simulation", {})
    for k, v in sim.items():
        if k == "start":
            sc.start = v if isinstance(v, datetime) else datetime.fromisoformat(str(v))
        elif k in ("days", "step_s", "seed"):
            setattr(sc, k, type(getattr(sc, k))(v))
        else:
            raise ValueError(f"[simulation] unknown key {k!r}")
    _apply(sc.weather, data.get("weather", {}), "weather")
    _apply(sc.control, data.get("control", {}), "control")
    _apply(sc.ahu, data.get("ahu", {}), "ahu")
    sch = dict(data.get("schedule", {}))
    for k in ("ahu_start", "ahu_stop", "occupancy_start", "occupancy_stop"):
        if k in sch:
            sch[k] = _hhmm(sch[k])
    if "days" in sch:
        sch["days"] = tuple(int(d) for d in sch["days"])
    _apply(sc.schedule, sch, "schedule")
    if "zone" in data:
        sc.zones = [ZoneParams(**z) for z in data["zone"]]
    for f in data.get("fault", []):
        f = dict(f)
        fid, start, end = f.pop("id"), f.pop("start"), f.pop("end", None)
        start = start if isinstance(start, datetime) else datetime.fromisoformat(str(start))
        if end is not None and not isinstance(end, datetime):
            end = datetime.fromisoformat(str(end))
        sc.faults.append(Fault(fid, start, end, f))
    if sc.step_s <= 0 or sc.days <= 0:
        raise ValueError("days and step_s must be positive")
    return sc
