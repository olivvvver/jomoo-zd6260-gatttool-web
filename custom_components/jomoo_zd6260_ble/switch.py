"""开关实体：自动冲水 / 自动翻盖 / 光感夜灯 / 脚感 / 预湿润 / 关盖冲厕."""

from __future__ import annotations

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import JomooCoordinator
from .entity import JomooEntity

# key, 名称, 图标
SWITCHES: list[tuple[str, str, str]] = [
    ("auto_flush", "自动冲水", "mdi:water-check"),
    ("auto_cover", "自动翻盖", "mdi:auto-fix"),
    ("light_sensor", "光感夜灯", "mdi:lightbulb-auto"),
    ("foot_sensor", "脚感控制", "mdi:foot-print"),
    ("pre_wetting", "预湿润", "mdi:water-percent"),
    ("close_cover_flush", "关盖冲厕", "mdi:toilet"),
    ("auto_temp", "四季温感", "mdi:thermometer-auto"),
]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry,
                            async_add_entities: AddEntitiesCallback) -> None:
    coordinator: JomooCoordinator = hass.data[entry.domain][entry.entry_id]
    async_add_entities(
        JomooSwitch(coordinator, key, name, icon) for key, name, icon in SWITCHES
    )


class JomooSwitch(JomooEntity, SwitchEntity):
    def __init__(self, coordinator: JomooCoordinator, key: str, name: str,
                 icon: str) -> None:
        super().__init__(coordinator, key, name, icon)
        self._key = key

    @property
    def is_on(self) -> bool | None:
        return self.coordinator.value(self._key)

    async def async_turn_on(self, **kwargs) -> None:
        await self.coordinator.async_set_switch(self._key, True)

    async def async_turn_off(self, **kwargs) -> None:
        await self.coordinator.async_set_switch(self._key, False)
