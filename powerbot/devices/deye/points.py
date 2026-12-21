"""Deye hybrid inverter data points, as Deye Cloud's /device/latest reports them, mapped onto the shared Snapshot.

Keys and units come from dumps of a SUN-12K-SG05LP3-EU-SM2 with the grid out and back (tools/dump_deye.py):
values arrive as strings, voltages in V, powers in W. Deye reports the battery power positive while it
discharges and negative while it charges, the opposite of the Snapshot.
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
LOAD_PHASES_W = ("LoadPowerL1", "LoadPowerL2", "LoadPowerL3")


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
    grid_phases_v = tuple(_number(points, key) for key in GRID_VOLTAGES)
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
        grid_v=min(grid_phases_v),
        grid_hz=_number(points, GRID_HZ),
        gen_running=False,
        grid_phases_v=grid_phases_v,
        load_phases_w=_load_phases(points),
    )


# Per-phase load is a detail of /status: a reading without it still counts.
def _load_phases(points: Mapping[str, object]) -> tuple[int, ...] | None:
    try:
        return tuple(round(_number(points, key)) for key in LOAD_PHASES_W)
    except InvalidPoints:
        return None
