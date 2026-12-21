from collections.abc import Callable
from datetime import datetime
from typing import Any, Protocol

from powerbot.devices.ecoflow.api import EcoFlowConfig
from powerbot.devices.ecoflow.client import EcoFlowClient
from powerbot.devices.luxpower.client import DongleClient, DongleConfig
from powerbot.devices.snapshot import Snapshot

DeviceConfig = DongleConfig | EcoFlowConfig


class DeviceClient(Protocol):
    async def read_snapshot(self, taken_at: datetime) -> Snapshot: ...

    async def close(self) -> None: ...


_CLIENTS: dict[type, Callable[[Any], DeviceClient]] = {
    DongleConfig: DongleClient,
    EcoFlowConfig: EcoFlowClient,
}


def device_client(config: DeviceConfig) -> DeviceClient:
    return _CLIENTS[type(config)](config)
