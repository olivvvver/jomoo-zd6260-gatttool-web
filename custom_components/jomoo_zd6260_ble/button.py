"""按钮实体：冲水 / 翻盖 / 清洗 / 连接管理."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import JomooCoordinator
from .entity import JomooEntity
from .protocol import (
    ORDER_COVER_CLOSE,
    ORDER_COVER_OPEN,
    ORDER_COVER_RING_OPEN,
    ORDER_DEFECATION,
    ORDER_DRY,
    ORDER_FLUSH_LARGE,
    ORDER_FLUSH_SMALL,
    ORDER_HIP,
    ORDER_NOZZLE_CLEAN,
    ORDER_STOP,
    ORDER_WOMAN,
)

# key, 名称, 图标, 动作码
ACTIONS: list[tuple[str, str, str, int]] = [
    ("flush_large", "大冲", "mdi:water-pump", ORDER_FLUSH_LARGE),
    ("flush_small", "小冲", "mdi:water-pump", ORDER_FLUSH_SMALL),
    ("stop", "停止", "mdi:stop-circle-outline", ORDER_STOP),
    ("cover_close", "关盖", "mdi:toilet", ORDER_COVER_CLOSE),
    ("cover_open", "开盖", "mdi:toilet", ORDER_COVER_OPEN),
    ("cover_ring_open", "开盖开圈", "mdi:toilet", ORDER_COVER_RING_OPEN),
    ("hip_wash", "臀洗", "mdi:shower", ORDER_HIP),
    ("woman_wash", "妇洗", "mdi:shower-head", ORDER_WOMAN),
    ("defecation_wash", "助便洗", "mdi:shower", ORDER_DEFECATION),
    ("dry", "暖风烘干", "mdi:weather-windy", ORDER_DRY),
    ("nozzle_clean", "喷嘴清洁", "mdi:spray-bottle", ORDER_NOZZLE_CLEAN),
]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry,
                            async_add_entities: AddEntitiesCallback) -> None:
    coordinator: JomooCoordinator = hass.data[entry.domain][entry.entry_id]
    entities: list[ButtonEntity] = [
        JomooActionButton(coordinator, key, name, icon, order)
        for key, name, icon, order in ACTIONS
    ]
    entities += [
        JomooConnectButton(coordinator, "connect", "连接", "mdi:bluetooth-connect"),
        JomooConnectButton(coordinator, "disconnect", "断开连接", "mdi:bluetooth-off"),
        JomooRefreshButton(coordinator, "refresh", "刷新状态", "mdi:refresh"),
    ]
    async_add_entities(entities)


class JomooActionButton(JomooEntity, ButtonEntity):
    """下发一个动作码（19 字节动作帧，带全量参数）."""

    def __init__(self, coordinator: JomooCoordinator, key: str, name: str,
                 icon: str, order: int) -> None:
        super().__init__(coordinator, key, name, icon)
        self._order = order

    async def async_press(self) -> None:
        await self.coordinator.async_action(self._order)


class JomooSimpleButton(JomooEntity, ButtonEntity):
    _action: Callable[[JomooCoordinator], Awaitable[object]] | None = None

    async def async_press(self) -> None:
        assert self._action is not None
        await self._action(self.coordinator)


class JomooConnectButton(JomooSimpleButton):
    def __init__(self, coordinator: JomooCoordinator, key: str, name: str,
                 icon: str) -> None:
        super().__init__(coordinator, key, name, icon)
        self._action = (
            lambda c: c.async_connect() if key == "connect" else c.async_disconnect()
        )


class JomooRefreshButton(JomooSimpleButton):
    def __init__(self, coordinator: JomooCoordinator, key: str, name: str,
                 icon: str) -> None:
        super().__init__(coordinator, key, name, icon)

        async def _refresh(c: JomooCoordinator) -> None:
            await c.async_refresh_state()
            await c.async_query_extras()

        self._action = _refresh
