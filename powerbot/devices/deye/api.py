"""Deye Cloud OpenAPI (developer.deyecloud.com): a bearer token from the account login, then JSON POSTs."""

import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from http import HTTPStatus

import aiohttp

from powerbot.devices.snapshot import DeviceError

DEFAULT_API_URL = "https://eu1-developer.deyecloud.com/v1.0"
TOKEN_PATH = "/account/token"
STATIONS_PATH = "/station/listWithDevice"
LATEST_PATH = "/device/latest"
SUCCESS_CODE = "1000000"
MAX_LATEST_DEVICES = 10
STATIONS_PAGE_SIZE = 50
# A token lives about 60 days; renewing it a little early keeps a request from racing its expiry.
TOKEN_RENEW_MARGIN_SECONDS = 3600


class DeyeError(DeviceError):
    pass


@dataclass(frozen=True)
class DeyeConfig:
    app_id: str
    app_secret: str = field(repr=False)
    email: str
    # The API takes the password's SHA-256, never the password itself, so only the hash is kept.
    password_sha256: str = field(repr=False)
    serial: str = ""
    api_url: str = DEFAULT_API_URL
    timeout: float = 10.0


class DeyeApi:
    def __init__(self, config: DeyeConfig):
        self._config = config
        self._timeout = aiohttp.ClientTimeout(total=config.timeout)
        self._session: aiohttp.ClientSession | None = None
        self._token: str | None = None
        self._token_renew_at = 0.0

    async def stations(self) -> list[dict]:
        body = await self._authorized_post(STATIONS_PATH, {"page": 1, "size": STATIONS_PAGE_SIZE})
        stations = body.get("stationList")
        if not isinstance(stations, list):
            raise DeyeError("the station list is not a JSON array")
        return stations

    async def latest(self, serials: Sequence[str]) -> list[dict]:
        body = await self._authorized_post(LATEST_PATH, {"deviceList": list(serials)})
        data = body.get("deviceDataList")
        if not isinstance(data, list):
            raise DeyeError("the latest device data is not a JSON array")
        return data

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()
            self._session = None

    async def _authorized_post(self, path: str, payload: Mapping[str, object]) -> dict:
        token = await self._valid_token()
        return await self._post(path, payload, headers={"Authorization": f"Bearer {token}"})

    async def _valid_token(self) -> str:
        if self._token is None or time.monotonic() >= self._token_renew_at:
            config = self._config
            payload = {"appSecret": config.app_secret, "email": config.email, "password": config.password_sha256}
            body = await self._post(TOKEN_PATH, payload, params={"appId": config.app_id})
            token = body.get("accessToken")
            if not isinstance(token, str) or not token.strip():
                raise DeyeError("the token reply has no access token")
            self._token = token.strip().removeprefix("Bearer ").removeprefix("bearer ")
            lifetime = _seconds(body.get("expiresIn"))
            self._token_renew_at = time.monotonic() + lifetime - TOKEN_RENEW_MARGIN_SECONDS
        return self._token

    async def _post(
        self,
        path: str,
        payload: Mapping[str, object],
        params: Mapping[str, str] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> dict:
        if self._session is None:
            self._session = aiohttp.ClientSession(timeout=self._timeout)
        try:
            async with self._session.post(
                self._config.api_url + path, json=payload, params=params, headers=headers
            ) as response:
                if response.status != HTTPStatus.OK:
                    raise DeyeError(f"HTTP {response.status} from {path}")
                body = await response.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
            raise DeyeError(f"requesting {path}: {exc!r}") from exc
        if not isinstance(body, dict):
            raise DeyeError(f"the reply from {path} is not a JSON object")
        if body.get("success") is not True or str(body.get("code")) != SUCCESS_CODE:
            raise DeyeError(f"{path} failed with code {body.get('code')}: {body.get('msg')}")
        return body


def _seconds(value: object) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0
