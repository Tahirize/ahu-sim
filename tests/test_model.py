import csv
import io
from datetime import datetime, timedelta

import pytest

from ahu_sim.export import dataset, points_csv, points_ede
from ahu_sim.faults import Fault, FaultSchedule
from ahu_sim.points import build_points, modbus_map, write_point
from ahu_sim.scenario import Scenario, from_dict, load
from ahu_sim.simulator import Simulator

MON = datetime(2026, 1, 5)


def rows_for(sc: Scenario, truth: bool = False) -> list[dict]:
    buf = io.StringIO()
    dataset(sc, buf, truth=truth)
    out = []
    for r in csv.DictReader(io.StringIO(buf.getvalue())):
        r = {k: (v if k in ("timestamp", "fault") else float(v)) for k, v in r.items()}
        r["t"] = datetime.fromisoformat(r["timestamp"])
        out.append(r)
    return out


def occupied_late(r: dict) -> bool:
    return r["OCC"] == 1.0 and r["t"].hour >= 11


def test_normal_week_keeps_comfort_and_tracks_supply_setpoint():
    rows = rows_for(Scenario(days=7, step_s=300))
    zones = [(r["ZN1_T"] + r["ZN2_T"] + r["ZN3_T"]) / 3 for r in rows if occupied_late(r)]
    assert zones and 19.5 < min(zones) and max(zones) < 23.5
    running = [abs(r["SAT"] - r["SAT_SP"]) for r in rows if r["SF_STS"] == 1.0 and r["t"].hour >= 9]
    assert sum(running) / len(running) < 0.5
    assert all(r["fault"] == "none" for r in rows)


def test_meters_only_increase():
    rows = rows_for(Scenario(days=3, step_s=600))
    for k in ("E_FAN", "E_HEAT", "E_COOL"):
        vals = [r[k] for r in rows]
        assert all(b >= a for a, b in zip(vals, vals[1:]))
    assert rows[-1]["E_FAN"] > 0 and rows[-1]["E_HEAT"] > 0


def test_unit_is_off_at_night_and_on_weekdays():
    rows = rows_for(Scenario(days=7, step_s=600))
    assert all(r["SF_STS"] == 0.0 for r in rows if r["t"].hour == 3)
    assert all(r["SF_STS"] == 0.0 for r in rows if r["t"].weekday() >= 5)
    assert any(r["SF_STS"] == 1.0 for r in rows if r["t"].weekday() < 5 and r["t"].hour == 10)


def fault_rows(fid: str, truth: bool = False, **params) -> list[dict]:
    f = Fault(fid, MON + timedelta(days=1), MON + timedelta(days=3), params)
    return [r for r in rows_for(Scenario(days=4, step_s=300, faults=[f]), truth=truth) if r["fault"] == fid]


def test_damper_stuck_open_makes_mixed_air_follow_outdoor_air():
    rows = [r for r in fault_rows("oa_damper_stuck", position=1.0) if r["SF_STS"] == 1.0]
    assert rows and max(abs(r["MAT"] - r["OAT"]) for r in rows) < 0.6
    assert any(r["OA_DMPR"] < 99 for r in rows)  # the command says otherwise: that is the symptom


def test_heating_valve_leak_heats_air_with_valve_closed():
    rows = [r for r in fault_rows("heating_valve_leak", leak=0.3) if r["SF_STS"] == 1.0 and r["HC_VLV"] < 0.5]
    assert rows and max(r["SAT"] - r["MAT"] for r in rows) > 5.0


def test_sensor_bias_is_visible_against_truth():
    rows = [r for r in fault_rows("sat_sensor_bias", truth=True, bias_k=3.0)]
    diffs = [r["SAT"] - r["SAT_TRUE"] for r in rows]
    assert abs(sum(diffs) / len(diffs) - 3.0) < 0.1


def test_zone_sensor_drift_grows_with_time():
    rows = fault_rows("zone_sensor_drift", truth=True, zone=2, rate_k_per_day=1.0)
    first, last = rows[0], rows[-1]
    assert last["ZN2_T"] - last["ZN2_T_TRUE"] > first["ZN2_T"] - first["ZN2_T_TRUE"] + 1.5


def test_fan_failure_status_disagrees_with_command():
    rows = [r for r in fault_rows("fan_failure") if r["SF_CMD"] == 1.0]
    assert rows and all(r["SF_STS"] == 0.0 and r["SF_PWR"] == 0.0 for r in rows)


def test_schedule_override_runs_at_night():
    rows = [r for r in fault_rows("schedule_override") if r["t"].hour == 3]
    assert rows and all(r["SF_STS"] == 1.0 for r in rows)


def test_labels_only_inside_the_fault_window():
    f = Fault("fan_failure", MON + timedelta(days=1), MON + timedelta(days=2))
    rows = rows_for(Scenario(days=3, step_s=3600, faults=[f]))
    for r in rows:
        inside = MON + timedelta(days=1) <= r["t"] < MON + timedelta(days=2)
        assert (r["fault"] == "fan_failure") == inside


def test_override_then_release():
    sim = Simulator(MON + timedelta(hours=11))
    sim.step(1800)
    sim.set_override("HC_VLV", 1.0, source="test")
    sim.step(600)
    assert sim.effective_output("HC_VLV") == 1.0 and sim.state.heating_kw > 30
    sim.set_override("HC_VLV", None, source="test")
    assert "HC_VLV" not in sim.overrides


def test_writes_are_validated():
    sim = Simulator(MON)
    write_point(sim, "ZN_SP", 22.5)
    write_point(sim, "MIN_OA", 40)
    write_point(sim, "MODE", 3)
    assert sim.zone_setpoint == 22.5 and sim.min_oa == pytest.approx(0.4) and sim.mode == 3
    with pytest.raises(ValueError):
        write_point(sim, "ZN_SP", 45)
    with pytest.raises(KeyError):
        write_point(sim, "SAT", 20)


def test_unknown_fault_or_parameter_is_refused():
    with pytest.raises(ValueError):
        Fault("compressor_on_fire", MON)
    with pytest.raises(ValueError):
        Fault("oa_damper_stuck", MON, params={"angle": 3})


def test_scenario_from_toml(tmp_path):
    p = tmp_path / "s.toml"
    p.write_text('[simulation]\nstart = 2026-07-06T00:00:00\ndays = 2\nstep_s = 900\n\n[schedule]\nahu_start = "07:00"\n\n'
                 '[[fault]]\nid = "cooling_valve_stuck"\nstart = 2026-07-07T00:00:00\nposition = 0.0\n', encoding="utf-8")
    sc = load(p)
    assert sc.start.month == 7 and sc.schedule.ahu_start.hour == 7 and sc.faults[0].p("position") == 0.0
    with pytest.raises(ValueError):
        from_dict({"weather": {"rain": 1}})


def test_points_exports():
    pts = build_points(3)
    names = [p.name for p in pts]
    assert len(names) == len(set(names))
    inputs, holding = modbus_map(pts)
    assert sorted(inputs) == list(range(0, 2 * len(pts), 2))
    assert "HC_VLV_OVR" in holding.values() and "ZN_SP" in holding.values()
    ede = points_ede(3).splitlines()
    assert ede[0].startswith("#Engineering-Data-Exchange") and "VERSION_OF_LAYOUT;2.3" in ede
    data = [line for line in ede if not line.startswith(("#", "PROJECT_NAME", "VERSION_", "TIMESTAMP_", "AUTHOR_"))]
    assert len(data) == len(pts) + 1
    sat = next(line for line in data if line.startswith("SAT;"))
    assert sat.split(";")[3] == "0" and sat.split(";")[14] == "62"
    assert "brick_class" in points_csv(3).splitlines()[0]
