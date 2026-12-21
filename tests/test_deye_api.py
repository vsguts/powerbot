import pytest

from powerbot.devices.deye.api import DeyeApi, DeyeConfig, DeyeError
from tests.fake_deye import APP_ID, APP_SECRET, EMAIL, INVERTER_SN, PASSWORD_SHA256, FakeDeyeCloud


def test_config_defaults_to_the_european_cloud_and_hides_the_secrets():
    config = DeyeConfig(APP_ID, APP_SECRET, EMAIL, PASSWORD_SHA256)
    assert config.api_url == "https://eu1-developer.deyecloud.com/v1.0"
    assert APP_SECRET not in repr(config)
    assert PASSWORD_SHA256 not in repr(config)


@pytest.fixture
async def cloud():
    async with FakeDeyeCloud() as fake:
        yield fake


@pytest.fixture
async def api(cloud):
    client = DeyeApi(cloud.config())
    yield client
    await client.close()


async def test_stations_come_with_their_devices(api):
    stations = await api.stations()
    assert [device["deviceSn"] for device in stations[0]["deviceListItems"]][0] == INVERTER_SN


async def test_latest_data_of_the_given_inverters(api, cloud):
    latest = await api.latest([INVERTER_SN])
    assert cloud.latest_requests == [[INVERTER_SN]]
    assert latest[0]["dataList"][0]["key"] == "SOC"


async def test_one_token_serves_several_requests(api, cloud):
    await api.stations()
    await api.latest([INVERTER_SN])
    assert cloud.token_requests == 1


async def test_a_token_close_to_its_expiry_is_renewed(api, cloud):
    cloud.expires_in = "60"
    await api.stations()
    await api.stations()
    assert cloud.token_requests == 2


async def test_a_reply_without_a_lifetime_renews_the_token_every_time(api, cloud):
    cloud.expires_in = None
    await api.stations()
    await api.stations()
    assert cloud.token_requests == 2


async def test_a_wrong_password_is_reported_with_the_cloud_code_and_message(cloud):
    client = DeyeApi(cloud.config(password_sha256="0" * 64))
    try:
        with pytest.raises(DeyeError, match="2101019: auth failed") as error:
            await client.stations()
    finally:
        await client.close()
    assert "0" * 64 not in str(error.value)


async def test_an_http_error_is_a_device_error(api, cloud):
    cloud.status = 503
    with pytest.raises(DeyeError, match="HTTP 503"):
        await api.stations()


async def test_an_unreachable_cloud_is_a_device_error():
    client = DeyeApi(DeyeConfig(APP_ID, APP_SECRET, EMAIL, PASSWORD_SHA256, api_url="http://127.0.0.1:9", timeout=1))
    try:
        with pytest.raises(DeyeError, match="requesting /account/token"):
            await client.stations()
    finally:
        await client.close()
