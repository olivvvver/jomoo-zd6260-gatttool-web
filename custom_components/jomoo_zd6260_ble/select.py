"""选择器实体：座温 / 水温 / 风温 / 水压 / 喷嘴位置 / 宽幅."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import JomooCoordinator
from .entity import JomooEntity
from .protocol import LEVEL_ATTR, LEVEL_BASE, LEVEL_TEXTS

# key, 名称, 图标
SELECTS: list[tuple[str, str, str]] = [
    ("seat_temp", "座温", "mdi:seat-heater"),
    ("water_temp", "水温", "mdi:water-thermometer"),
    ("air_temp", "风温", "mdi:thermometer"),
    ("hip_pressure", "臀洗水压", "mdi:water"),
    ("woman_pressure", "妇洗水压", "mdi:water"),
    ("hip_nozzle", "臀洗喷嘴位置", "mdi:arrow-expand-horizontal"),
    ("woman_nozzle", "妇洗喷嘴位置", "mdi:arrow-expand-horizontal"),
    ("wide_wash", "宽幅", "mdi:arrow-expand-all"),
]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry,
                            async_add_entities: AddEntitiesCallback) -> None:
    coordinator: JomooCoordinator = hass.data[entry.domain][entry.entry_id]
    async_add_entities(
        JomooSelect(coordinator, key, name, icon) for key, name, icon in SELECTS
    )


class JomooSelect(JomooEntity, SelectEntity):
    def __init__(self, coordinator: JomooCoordinator, key: str, name: str,
                 icon: str) -> None:
        super().__init__(coordinator, key, name, icon)
        self._key = key
        self._attr_options = LEVEL_TEXTS[key]

    @property
    def current_option(self) -> str | None:
        value = self.coordinator.value(self._key)
        if value is None:
            return None
        index = int(value) - LEVEL_BASE[self._key]
        options = self._attr_options
        if 0 <= index < len(options):
            return options[index]
        return None

    async def async_select_option(self, option: str) -> None:
        index = self._attr_options.index(option)
        await self.coordinator.async_set_level(
            self._key, index + LEVEL_BASE[self._key]
        )
