import hashlib

from aiohttp import test_utils, web

from powerbot.devices.deye.api import LATEST_PATH, STATIONS_PATH, TOKEN_PATH, DeyeConfig

APP_ID = "202612210000001"
APP_SECRET = "test-app-secret"
EMAIL = "owner@example.com"
PASSWORD_SHA256 = hashlib.sha256(b"test-password").hexdigest()
INVERTER_SN = "2400000001"
COLLECTOR_SN = "3100000001"
TOKEN = "test-token"
API_PREFIX = "/v1.0"
OK = {"success": True, "code": "1000000", "msg": "success"}


class FakeDeyeCloud:
    """Local Deye Cloud OpenAPI that checks the login and the bearer token like the real cloud."""

    def __init__(self):
        self.stations: object = [
            {
                "id": 10,
                "name": "Home",
                "deviceListItems": [
                    {"deviceSn": INVERTER_SN, "deviceType": "INVERTER", "stationId": 10},
                    {"deviceSn": COLLECTOR_SN, "deviceType": "COLLECTOR", "stationId": 10},
                ],
            }
        ]
        self.device_state = 1
        self.collection_time = 1_800_000_000
        self.data_list: list[dict] = [{"key": "SOC", "value": "87", "unit": "%", "name": "SOC"}]
        self.expires_in: object = "5183999"
        self.status = 200
        self.token_requests = 0
        self.latest_requests: list[list[str]] = []
        self.url = ""
        self._server: test_utils.TestServer | None = None

    def config(self, password_sha256: str = PASSWORD_SHA256, serial: str = "") -> DeyeConfig:
        return DeyeConfig(APP_ID, APP_SECRET, EMAIL, password_sha256, serial=serial, api_url=self.url, timeout=2)

    async def __aenter__(self) -> "FakeDeyeCloud":
        app = web.Application()
        app.router.add_post(API_PREFIX + TOKEN_PATH, self._token)
        app.router.add_post(API_PREFIX + STATIONS_PATH, self._stations)
        app.router.add_post(API_PREFIX + LATEST_PATH, self._latest)
        self._server = test_utils.TestServer(app)
        await self._server.start_server()
        self.url = str(self._server.make_url(API_PREFIX))
        return self

    async def __aexit__(self, *exc_info) -> None:
        await self._server.close()

    async def _token(self, request: web.Request) -> web.Response:
        if self.status != 200:
            return web.Response(status=self.status)
        self.token_requests += 1
        body = await request.json()
        login = (request.query.get("appId"), body.get("appSecret"), body.get("email"), body.get("password"))
        if login != (APP_ID, APP_SECRET, EMAIL, PASSWORD_SHA256):
            return web.json_response({"success": False, "code": "2101019", "msg": "auth failed"})
        # The documented reply carries the token with its scheme, as "Bearer <token>".
        return web.json_response(OK | {"accessToken": f"Bearer {TOKEN}", "expiresIn": self.expires_in})

    async def _stations(self, request: web.Request) -> web.Response:
        if not self._authorized(request):
            return web.Response(status=401)
        return web.json_response(OK | {"stationList": self.stations})

    async def _latest(self, request: web.Request) -> web.Response:
        if not self._authorized(request):
            return web.Response(status=401)
        serials = (await request.json())["deviceList"]
        self.latest_requests.append(serials)
        data = [
            {
                "deviceSn": sn,
                "deviceType": "INVERTER",
                "deviceState": self.device_state,
                "collectionTime": self.collection_time,
                "dataList": self.data_list,
            }
            for sn in serials
            if sn == INVERTER_SN
        ]
        return web.json_response(OK | {"deviceDataList": data})

    @staticmethod
    def _authorized(request: web.Request) -> bool:
        return request.headers.get("Authorization") == f"Bearer {TOKEN}"
