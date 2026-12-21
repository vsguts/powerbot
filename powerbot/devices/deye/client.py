from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from powerbot.devices.deye.api import DeyeApi, DeyeConfig, DeyeError
from powerbot.devices.deye.points import InvalidPoints, decode_points, points_by_key
from powerbot.devices.snapshot import Snapshot

OFFLINE = 3
# The dongle reports every few minutes; older data means it stopped, and the cloud would keep serving it.
STALE_AFTER = timedelta(minutes=10)


def _utc_now() -> datetime:
    return datetime.now(UTC)


class DeyeClient:
    def __init__(self, config: DeyeConfig, now: Callable[[], datetime] = _utc_now):
        self._serial = config.serial
        self._api = DeyeApi(config)
        self._now = now

    async def read_snapshot(self, taken_at: datetime) -> Snapshot:
        latest = await self._api.latest([self._serial])
        item = next((entry for entry in latest if entry.get("deviceSn") == self._serial), None)
        if item is None:
            raise DeyeError(f"inverter {self._serial} is not on this Deye Cloud account")
        if item.get("deviceState") == OFFLINE:
            raise DeyeError(f"inverter {self._serial} is offline")
        self._ensure_fresh(item.get("collectionTime"))
        try:
            return decode_points(points_by_key(item.get("dataList") or []), taken_at)
        except InvalidPoints as exc:
            raise DeyeError(str(exc)) from exc

    async def close(self) -> None:
        await self._api.close()

    def _ensure_fresh(self, collected: object) -> None:
        if not isinstance(collected, int | float) or isinstance(collected, bool):
            raise DeyeError(f"inverter {self._serial} reported no collection time")
        age = self._now() - datetime.fromtimestamp(collected, UTC)
        if age > STALE_AFTER:
            raise DeyeError(f"inverter {self._serial} last reported {int(age.total_seconds() // 60)} min ago")
