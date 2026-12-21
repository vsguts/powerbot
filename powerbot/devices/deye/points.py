"""Deye hybrid inverter data points, as Deye Cloud's /device/latest reports them, mapped onto the shared Snapshot.

Keys and units come from a dump of a SUN-12K-SG05LP3-EU-SM2 taken while the grid was out
(tools/dump_deye.py): values arrive as strings, voltages in V, powers in W. The battery power's sign is
inferred from that dump only (positive while discharging) until a dump taken while the battery charges.
"""

from collections.abc import Mapping, Sequence
from datetime import datetime

from powerbot.devices.snapshot import Snapshot

SOC = "SOC"
BATTERY_W = "BatteryPower"
LOAD_W = "TotalConsumptionPower"
PV_W = ("DCPowerPV1", "DCPowerPV2", "DCPowerPV3", "DCPowerPV4")
GRID_VOLTAGES = ("GridVoltageL1", "GridVoltageL2", "GridVoltageL3")
GRID_HZ = "GridFrequency"


class InvalidPoints(ValueError):
    pass


def points_by_key(data_list: Sequence[Mapping[str, object]]) -> dict[str, object]:
    return {point["key"]: point.get("value") for point in data_list if isinstance(point, Mapping) and "key" in point}


def _number(points: Mapping[str, object], key: str) -> float:
    value = points.get(key)
    try:
        return float(value)
    except (TypeError, ValueError):
        raise InvalidPoints(f"{key} is missing or not a number: {value!r}") from None


def decode_points(points: Mapping[str, object], taken_at: datetime) -> Snapshot:
    soc = round(_number(points, SOC))
    if not 0 <= soc <= 100:
        raise InvalidPoints(f"implausible SOC {soc}%")
    return Snapshot(
        taken_at=taken_at,
        soc=soc,
        battery_w=-round(_number(points, BATTERY_W)),
        pv_w=round(sum(_number(points, key) for key in PV_W if key in points)),
        load_w=round(_number(points, LOAD_W)),
        # The inverter drops the grid when any phase fails, so the weakest phase decides for the whole house.
        grid_v=min(_number(points, key) for key in GRID_VOLTAGES),
        grid_hz=_number(points, GRID_HZ),
        gen_running=False,
    )
