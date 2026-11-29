"""Exports: labelled datasets (CSV) and point lists (CSV, BACnet EDE). Exports.

The EDE file follows the layout 2.3 of the Engineering Data Exchange format published by the
BACnet Interest Group Europe: semicolon separated, header lines, then one line per object.
"""
from __future__ import annotations

import csv
import io
from datetime import datetime, timedelta
from typing import IO

from .points import Point, build_points
from .scenario import Scenario

OBJECT_TYPE_CODE = {
    "analog-input": 0, "analog-output": 1, "analog-value": 2,
    "binary-input": 3, "binary-output": 4, "binary-value": 5,
    "device": 8, "multi-state-value": 19,
}
UNIT_CODE = {"degreesCelsius": 62, "percent": 98, "kilowatts": 48, "kilowattHours": 19, "noUnits": 95}


def dataset(sc: Scenario, out: IO[str], truth: bool = False) -> int:
    """Run the scenario and write one CSV row per sampling period. Returns the number of rows."""
    sim = sc.simulator()
    points = build_points(len(sc.zones))
    cols = ["timestamp"] + [p.name for p in points] + (list(sim.true_values()) if truth else []) + ["fault"]
    w = csv.writer(out, lineterminator="\n")
    w.writerow(cols)
    end = sc.start + timedelta(days=sc.days)
    n = 0
    while sim.time <= end:
        row = [sim.time.isoformat(timespec="seconds")] + [f"{p.read(sim):.3f}" for p in points]
        if truth:
            row += [f"{v:.3f}" for v in sim.true_values().values()]
        w.writerow(row + [sim.fault_label()])
        n += 1
        sim.step(sc.step_s)
    return n


def points_csv(n_zones: int = 3, lang: str = "fr") -> str:
    from .points import modbus_map
    points = build_points(n_zones)
    inputs, holding = modbus_map(points)
    hr_of = {v: k for k, v in holding.items()}
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["name", "description", "unit", "bacnet_object", "modbus_input_register", "modbus_holding_register", "writable", "brick_class"])
    for addr, p in inputs.items():
        desc = p.fr if lang == "fr" else p.en
        hr = hr_of.get(p.name, hr_of.get(f"{p.name}_OVR", ""))
        w.writerow([p.name, desc, p.symbol, f"{p.bacnet_type},{p.instance}", addr, hr, "override" if p.overridable else ("yes" if p.writable else "no"), p.brick])
    return buf.getvalue()


def points_ede(n_zones: int = 3, device_instance: int = 599, lang: str = "fr", project: str = "ahu-sim",
               stamp: datetime | None = None) -> str:
    points = build_points(n_zones)
    stamp = stamp or datetime(2026, 11, 29)
    buf = io.StringIO()
    buf.write("#Engineering-Data-Exchange - B.I.G.-EU\n")
    buf.write(f"PROJECT_NAME;{project}\n")
    buf.write("VERSION_OF_REFERENCEFILE;1\n")
    buf.write(f"TIMESTAMP_OF_LAST_CHANGE;{stamp.date().isoformat()}\n")
    buf.write(f"AUTHOR_OF_LAST_CHANGE;{project}\n")
    buf.write("VERSION_OF_LAYOUT;2.3\n")
    buf.write("#mandatory;mandatory;mandatory;mandatory;mandatory;optional;optional;optional;optional;optional;optional;optional;optional;optional;optional;optional\n")
    buf.write("# keyname;device obj.-instance;object-name;object-type;object-instance;description;present-value-default;"
              "min-present-value;max-present-value;settable;supports COV;hi-limit;low-limit;state-text-reference;unit-code;vendor-specific-address\n")
    rows = [[f"DEV_{device_instance}", device_instance, project, 8, device_instance, "Simulated AHU" if lang == "en" else "CTA simulée",
             "", "", "", "N", "N", "", "", "", "", ""]]
    for p in points:
        settable = "Y" if (p.writable or p.overridable) else "N"
        lo, hi = ("", "")
        if p.symbol == "%":
            lo, hi = "0", "100"
        elif p.name == "ZN_SP":
            lo, hi = "10", "30"
        rows.append([p.name, device_instance, p.name, OBJECT_TYPE_CODE[p.bacnet_type], p.instance, p.fr if lang == "fr" else p.en,
                     "", lo, hi, settable, "N", "", "", "", UNIT_CODE[p.unit] if p.bacnet_type.startswith("analog") else "", ""])
    for r in rows:
        buf.write(";".join(str(x) for x in r) + "\n")
    return buf.getvalue()
