import json
from pathlib import Path

import pytest

from powerbot.devices.deye.points import InvalidPoints, decode_points, points_by_key
from tests.factories import BASE

FIXTURES = Path(__file__).parent / "fixtures"
POINTS = points_by_key(json.loads((FIXTURES / "deye-grid-off.json").read_text())["dataList"])
GRID_ON_POINTS = points_by_key(json.loads((FIXTURES / "deye-grid-on.json").read_text())["dataList"])


def test_a_real_grid_off_reading():
    snapshot = decode_points(POINTS, BASE)
    assert snapshot.taken_at == BASE
    assert (snapshot.soc, snapshot.load_w, snapshot.pv_w) == (49, 1871, 0)
    assert snapshot.battery_w == -2002
    assert (snapshot.grid_v, snapshot.grid_hz) == (0.0, 0.0)
    assert not snapshot.grid_present
    assert not snapshot.gen_running


def test_a_real_grid_on_reading_while_the_battery_charges():
    snapshot = decode_points(GRID_ON_POINTS, BASE)
    assert (snapshot.soc, snapshot.load_w, snapshot.pv_w) == (38, 4370, 0)
    assert snapshot.battery_w == 3061
    # The lowest phase: the feeder sagged under the house's load right after the grid came back.
    assert (snapshot.grid_v, snapshot.grid_hz) == (197.4, 50.0)
    assert snapshot.grid_phases_v == (203.1, 200.4, 197.4)
    assert snapshot.load_phases_w == (2509, 1652, 209)
    assert snapshot.grid_present


def test_a_reading_without_per_phase_load_still_counts():
    points = {k: v for k, v in GRID_ON_POINTS.items() if k != "LoadPowerL2"}
    snapshot = decode_points(points, BASE)
    assert snapshot.load_phases_w is None
    assert snapshot.load_w == 4370


def test_all_three_phases_up_is_the_grid_present():
    points = POINTS | {"GridVoltageL1": "228.2", "GridVoltageL2": "230.0", "GridVoltageL3": "229.7", "GridFrequency": "50.00"}
    snapshot = decode_points(points, BASE)
    assert snapshot.grid_v == 228.2
    assert snapshot.grid_present


def test_one_phase_down_is_the_grid_lost():
    points = POINTS | {"GridVoltageL1": "228.2", "GridVoltageL2": "0.00", "GridVoltageL3": "229.7", "GridFrequency": "50.00"}
    assert not decode_points(points, BASE).grid_present


def test_charging_reads_as_a_positive_battery_power():
    assert decode_points(POINTS | {"BatteryPower": "-1500"}, BASE).battery_w == 1500


def test_solar_is_the_sum_of_the_strings_present():
    points = {k: v for k, v in POINTS.items() if k not in {"DCPowerPV3", "DCPowerPV4"}}
    assert decode_points(points | {"DCPowerPV1": "1200", "DCPowerPV2": "850"}, BASE).pv_w == 2050


@pytest.mark.parametrize(("key", "value"), [("SOC", None), ("GridVoltageL3", "n/a"), ("BatteryPower", "")])
def test_a_missing_or_broken_point_is_named(key, value):
    points = {k: v for k, v in POINTS.items() if k != key} if value is None else POINTS | {key: value}
    with pytest.raises(InvalidPoints, match=key):
        decode_points(points, BASE)


def test_an_implausible_soc_is_refused():
    with pytest.raises(InvalidPoints, match="SOC"):
        decode_points(POINTS | {"SOC": "130"}, BASE)


def test_points_without_a_key_are_skipped():
    assert points_by_key([{"key": "SOC", "value": "5"}, {"value": "x"}, "junk"]) == {"SOC": "5"}
