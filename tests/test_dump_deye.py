import json
from datetime import UTC, datetime, timedelta

import pytest

from tests.fake_deye import COLLECTOR_SN, INVERTER_SN, FakeDeyeCloud
from tools.dump_deye import dump


@pytest.fixture
async def cloud():
    async with FakeDeyeCloud() as fake:
        yield fake


def _minutes_after_collection(cloud: FakeDeyeCloud, minutes: int):
    return lambda: datetime.fromtimestamp(cloud.collection_time, UTC) + timedelta(minutes=minutes)


async def test_dump_prints_the_inverters_latest_data_as_json_and_the_rest_aside(cloud, capsys):
    assert await dump(cloud.config(), now=_minutes_after_collection(cloud, 3)) == 0
    out, err = capsys.readouterr()
    assert [item["deviceSn"] for item in json.loads(out)] == [INVERTER_SN]
    assert cloud.latest_requests == [[INVERTER_SN]]
    assert "Station 10 'Home'" in err and f"{COLLECTOR_SN} COLLECTOR" in err
    assert f"{INVERTER_SN}: online, data from 2027-01-15 08:00 UTC (3 min ago)" in err


async def test_dump_warns_that_an_offline_inverters_data_is_stale(cloud, capsys):
    cloud.device_state = 3
    assert await dump(cloud.config(), now=_minutes_after_collection(cloud, 90)) == 0
    assert "OFFLINE" in capsys.readouterr().err


async def test_dump_takes_only_the_configured_serial(cloud, capsys):
    assert await dump(cloud.config(serial=INVERTER_SN)) == 0
    assert cloud.latest_requests == [[INVERTER_SN]]


async def test_dump_fails_when_the_configured_serial_is_not_on_the_account(cloud, capsys):
    assert await dump(cloud.config(serial="2499999999")) == 1
    out, err = capsys.readouterr()
    assert out == ""
    assert "2499999999 is not on this account" in err and INVERTER_SN in err
    assert cloud.latest_requests == []


async def test_dump_fails_when_the_account_has_no_inverter(cloud, capsys):
    cloud.stations = [{"id": 10, "name": "Home", "deviceListItems": [{"deviceSn": COLLECTOR_SN, "deviceType": "COLLECTOR"}]}]
    assert await dump(cloud.config()) == 1
    assert "No inverter on this account" in capsys.readouterr().err
