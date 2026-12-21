import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from powerbot.devices.deye.client import DeyeClient
from powerbot.devices.snapshot import DeviceError
from tests.factories import BASE
from tests.fake_deye import INVERTER_SN, FakeDeyeCloud

GRID_OFF = json.loads((Path(__file__).parent / "fixtures" / "deye-grid-off.json").read_text())


@pytest.fixture
async def cloud():
    async with FakeDeyeCloud() as fake:
        fake.data_list = GRID_OFF["dataList"]
        yield fake


def _client(cloud: FakeDeyeCloud, minutes_since_collection: float = 2, serial: str = INVERTER_SN) -> DeyeClient:
    collected = datetime.fromtimestamp(cloud.collection_time, UTC)
    return DeyeClient(cloud.config(serial=serial), now=lambda: collected + timedelta(minutes=minutes_since_collection))


async def _read(client: DeyeClient):
    try:
        return await client.read_snapshot(BASE)
    finally:
        await client.close()


async def test_reads_a_snapshot_of_an_online_inverter(cloud):
    snapshot = await _read(_client(cloud))
    assert (snapshot.taken_at, snapshot.soc, snapshot.grid_present) == (BASE, 49, False)
    assert cloud.latest_requests == [[INVERTER_SN]]


async def test_an_alert_state_still_reads(cloud):
    cloud.device_state = 2
    assert (await _read(_client(cloud))).soc == 49


async def test_an_offline_inverter_is_a_device_error_not_its_last_values(cloud):
    # The cloud keeps answering with the last data it saw: a blackout would never show.
    cloud.device_state = 3
    with pytest.raises(DeviceError, match="offline"):
        await _read(_client(cloud))


async def test_stale_data_is_a_device_error(cloud):
    with pytest.raises(DeviceError, match="last reported 11 min ago"):
        await _read(_client(cloud, minutes_since_collection=11))


async def test_data_without_a_collection_time_is_a_device_error(cloud):
    cloud.collection_time = None
    client = DeyeClient(cloud.config(serial=INVERTER_SN))
    with pytest.raises(DeviceError, match="no collection time"):
        await _read(client)


async def test_an_inverter_missing_from_the_reply(cloud):
    with pytest.raises(DeviceError, match="not on this Deye Cloud account"):
        await _read(_client(cloud, serial="2499999999"))


async def test_broken_points_are_a_device_error(cloud):
    cloud.data_list = [{"key": "SOC", "value": "50"}]
    with pytest.raises(DeviceError, match="BatteryPower|GridVoltage|TotalConsumptionPower"):
        await _read(_client(cloud))
