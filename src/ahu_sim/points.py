"""Point list: what a supervisor sees, in BACnet and in Modbus. Liste des points.

Modbus: every value is an IEEE 754 float32 on two registers, most significant word first.
Input registers (function 4) hold every point; holding registers (functions 3, 6, 16) hold the
writable points and the overrides. Writing a negative value to an override releases it.
Percentages are 0 to 100 on both protocols. Binary values are 0 or 1.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from .simulator import MODE_AUTO, MODE_OFF, MODE_ON, OVERRIDABLE, Simulator


@dataclass(frozen=True)
class Point:
    name: str
    bacnet_type: str  # analog-input, analog-output, analog-value, binary-input, binary-output, binary-value, multi-state-value
    instance: int
    unit: str  # BACnet engineering unit name
    symbol: str
    fr: str
    en: str
    brick: str
    read: Callable[[Simulator], float]
    writable: bool = False
    overridable: bool = False


def _pct(x: float) -> float:
    return 100.0 * x


def build_points(n_zones: int = 3) -> list[Point]:
    """All points of the simulated device, in a stable order."""
    P: list[Point] = [
        Point("OAT", "analog-input", 1, "degreesCelsius", "°C", "Température extérieure", "Outdoor air temperature", "Outside_Air_Temperature_Sensor", lambda s: s.measured["OAT"]),
        Point("RAT", "analog-input", 2, "degreesCelsius", "°C", "Température d'air repris", "Return air temperature", "Return_Air_Temperature_Sensor", lambda s: s.measured["RAT"]),
        Point("MAT", "analog-input", 3, "degreesCelsius", "°C", "Température d'air mélangé", "Mixed air temperature", "Mixed_Air_Temperature_Sensor", lambda s: s.measured["MAT"]),
        Point("SAT", "analog-input", 4, "degreesCelsius", "°C", "Température de soufflage", "Supply air temperature", "Supply_Air_Temperature_Sensor", lambda s: s.measured["SAT"]),
        Point("SAT_SP", "analog-value", 1, "degreesCelsius", "°C", "Consigne de soufflage calculée", "Supply air temperature setpoint (computed)", "Supply_Air_Temperature_Setpoint", lambda s: s.state.sat_sp),
    ]
    for i in range(n_zones):
        P.append(Point(f"ZN{i + 1}_T", "analog-input", 5 + i, "degreesCelsius", "°C", f"Température d'ambiance zone {i + 1}", f"Zone {i + 1} air temperature",
                       "Zone_Air_Temperature_Sensor", lambda s, k=f"ZN{i + 1}_T": s.measured[k]))
    base = 5 + n_zones
    P += [
        Point("OA_DMPR", "analog-output", 1, "percent", "%", "Commande du registre d'air neuf", "Outdoor air damper command", "Damper_Position_Command", lambda s: _pct(s.effective_output("OA_DMPR")), overridable=True),
        Point("HC_VLV", "analog-output", 2, "percent", "%", "Commande de la vanne de batterie chaude", "Heating valve command", "Valve_Position_Command", lambda s: _pct(s.effective_output("HC_VLV")), overridable=True),
        Point("CC_VLV", "analog-output", 3, "percent", "%", "Commande de la vanne de batterie froide", "Cooling valve command", "Valve_Position_Command", lambda s: _pct(s.effective_output("CC_VLV")), overridable=True),
        Point("SF_CMD", "binary-output", 1, "noUnits", "", "Commande du ventilateur de soufflage", "Supply fan start/stop command", "Start_Stop_Command", lambda s: 1.0 if s.effective_output("SF_CMD") >= 0.5 else 0.0, overridable=True),
        Point("SF_STS", "binary-input", 1, "noUnits", "", "État du ventilateur de soufflage", "Supply fan status", "Fan_Status", lambda s: 1.0 if s.state.fan_status else 0.0),
        Point("SF_PWR", "analog-input", base, "kilowatts", "kW", "Puissance électrique du ventilateur", "Supply fan electric power", "Electric_Power_Sensor", lambda s: s.state.fan_kw),
        Point("HC_PWR", "analog-input", base + 1, "kilowatts", "kW", "Puissance thermique de la batterie chaude", "Heating coil thermal power", "Heating_Thermal_Power_Sensor", lambda s: s.state.heating_kw),
        Point("CC_PWR", "analog-input", base + 2, "kilowatts", "kW", "Puissance thermique de la batterie froide", "Cooling coil thermal power", "Thermal_Power_Sensor", lambda s: s.state.cooling_kw),
        Point("E_FAN", "analog-input", base + 3, "kilowattHours", "kWh", "Compteur d'énergie électrique de la ventilation", "Fan electric energy meter", "Electric_Energy_Sensor", lambda s: s.state.e_fan_kwh),
        Point("E_HEAT", "analog-input", base + 4, "kilowattHours", "kWh", "Compteur d'énergie thermique de chauffage", "Heating thermal energy meter", "Thermal_Energy_Usage_Sensor", lambda s: s.state.e_heat_kwh),
        Point("E_COOL", "analog-input", base + 5, "kilowattHours", "kWh", "Compteur d'énergie thermique de refroidissement", "Cooling thermal energy meter", "Thermal_Energy_Usage_Sensor", lambda s: s.state.e_cool_kwh),
        Point("OCC", "binary-value", 1, "noUnits", "", "Occupation selon l'horaire", "Scheduled occupancy", "Occupancy_Status", lambda s: 1.0 if s.state.occupied else 0.0),
        Point("ZN_SP", "analog-value", 2, "degreesCelsius", "°C", "Consigne d'ambiance", "Zone air temperature setpoint", "Zone_Air_Temperature_Setpoint", lambda s: s.zone_setpoint, writable=True),
        Point("MIN_OA", "analog-value", 3, "percent", "%", "Ouverture minimale d'air neuf", "Minimum outdoor air damper position", "Min_Position_Setpoint_Limit", lambda s: _pct(s.min_oa), writable=True),
        Point("MODE", "multi-state-value", 1, "noUnits", "", "Mode : 1 automatique, 2 marche forcée, 3 arrêt forcé", "Mode: 1 auto, 2 forced on, 3 forced off", "Mode_Command", lambda s: float(s.mode), writable=True),
    ]
    return P


def write_point(sim: Simulator, name: str, value: float) -> None:
    """Apply a write from a client (setpoints and mode). Raises ValueError when out of range."""
    if name == "ZN_SP":
        if not 10.0 <= value <= 30.0:
            raise ValueError("ZN_SP must be between 10 and 30 °C")
        sim.zone_setpoint = float(value)
    elif name == "MIN_OA":
        if not 0.0 <= value <= 100.0:
            raise ValueError("MIN_OA must be between 0 and 100 %")
        sim.min_oa = float(value) / 100.0
    elif name == "MODE":
        v = int(round(value))
        if v not in (MODE_AUTO, MODE_ON, MODE_OFF):
            raise ValueError("MODE must be 1, 2 or 3")
        sim.mode = v
    else:
        raise KeyError(f"{name} is not writable")


def override_value_to_sim(name: str, value: float) -> float:
    """Protocol value (percent, or 0/1) to simulator value (0..1)."""
    return value if name == "SF_CMD" else value / 100.0


# ------------------------------------------------------------------ Modbus register map
def modbus_map(points: list[Point]) -> tuple[dict[int, Point], dict[int, str]]:
    """Input register address -> point; holding register address -> writable point or override name."""
    inputs = {2 * i: p for i, p in enumerate(points)}
    holding: dict[int, str] = {}
    addr = 0
    for p in points:
        if p.writable:
            holding[addr] = p.name
            addr += 2
    for name in OVERRIDABLE:
        holding[addr] = f"{name}_OVR"
        addr += 2
    return inputs, holding
