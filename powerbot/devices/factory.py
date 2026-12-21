from collections.abc import Callable
from datetime import datetime
from typing import Any, Protocol

from powerbot.devices.deye.api import DeyeConfig
from powerbot.devices.deye.client import DeyeClient
from powerbot.devices.ecoflow.api import EcoFlowConfig
from powerbot.devices.ecoflow.client import EcoFlowClient
from powerbot.devices.luxpower.client import DongleClient, DongleConfig
from powerbot.devices.snapshot import Snapshot

DeviceConfig = DongleConfig | EcoFlowConfig | DeyeConfig


class DeviceClient(Protocol):
    async def read_snapshot(self, taken_at: datetime) -> Snapshot: ...

    async def close(self) -> None: ...


_CLIENTS: dict[type, Callable[[Any], DeviceClient]] = {
    DongleConfig: DongleClient,
    EcoFlowConfig: EcoFlowClient,
    DeyeConfig: DeyeClient,
}


def device_client(config: DeviceConfig) -> DeviceClient:
    return _CLIENTS[type(config)](config)
