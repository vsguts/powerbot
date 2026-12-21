"""Print Deye Cloud's latest data for the account's inverters as JSON, to map its fields onto a snapshot.

Stations, devices and how fresh the data is go to stderr, so stdout is a clean JSON file:
    docker compose run --rm -T bot python -m tools.dump_deye > deye.json

Without DEYE_SERIAL every inverter on the account is dumped.
"""

import asyncio
import json
import os
import sys
from collections.abc import Callable
from datetime import UTC, datetime

from powerbot.config import ConfigError, deye_config_from_env
from powerbot.devices.deye.api import MAX_LATEST_DEVICES, DeyeApi, DeyeConfig, DeyeError

INVERTER = "INVERTER"
# The cloud keeps answering with the last values it saw from an offline inverter.
DEVICE_STATES = {1: "online", 2: "online, with an alert", 3: "OFFLINE, the values are the last ones the cloud saw"}


def _utc_now() -> datetime:
    return datetime.now(UTC)


async def dump(config: DeyeConfig, now: Callable[[], datetime] = _utc_now) -> int:
    api = DeyeApi(config)
    try:
        stations = await api.stations()
        devices = [device for station in stations for device in station.get("deviceListItems") or []]
        _print_stations(stations)
        serials = _serials_to_dump(config.serial, devices)
        if not serials:
            return 1
        latest = await api.latest(serials)
    finally:
        await api.close()

    for item in latest:
        print(_freshness(item, now()), file=sys.stderr)
    print(json.dumps(latest, indent=2, sort_keys=True, ensure_ascii=False))
    return 0


def _print_stations(stations: list[dict]) -> None:
    if not stations:
        print("No stations on this account", file=sys.stderr)
    for station in stations:
        print(f"Station {station.get('id')} {station.get('name')!r}:", file=sys.stderr)
        for device in station.get("deviceListItems") or []:
            print(f"  {device.get('deviceSn')} {device.get('deviceType')}", file=sys.stderr)


def _serials_to_dump(serial: str, devices: list[dict]) -> list[str]:
    if serial:
        if serial in {device.get("deviceSn") for device in devices}:
            return [serial]
        print(f"{serial} is not on this account", file=sys.stderr)
        return []
    inverters = [device["deviceSn"] for device in devices if device.get("deviceType") == INVERTER]
    if not inverters:
        print("No inverter on this account", file=sys.stderr)
    elif len(inverters) > MAX_LATEST_DEVICES:
        print(f"Dumping the first {MAX_LATEST_DEVICES} of {len(inverters)} inverters", file=sys.stderr)
    return inverters[:MAX_LATEST_DEVICES]


def _freshness(item: dict, now: datetime) -> str:
    state = DEVICE_STATES.get(item.get("deviceState"), f"state {item.get('deviceState')}")
    collected = item.get("collectionTime")
    if not isinstance(collected, int | float):
        return f"{item.get('deviceSn')}: {state}, no collection time"
    collected_at = datetime.fromtimestamp(collected, UTC)
    age_minutes = int((now - collected_at).total_seconds() // 60)
    return f"{item.get('deviceSn')}: {state}, data from {collected_at:%Y-%m-%d %H:%M} UTC ({age_minutes} min ago)"


if __name__ == "__main__":
    try:
        sys.exit(asyncio.run(dump(deye_config_from_env(os.environ))))
    except (ConfigError, DeyeError) as exc:
        sys.exit(str(exc))
