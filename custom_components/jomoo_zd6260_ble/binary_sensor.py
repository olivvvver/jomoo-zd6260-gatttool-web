"""二值传感器：着座 / 盖 / 圈 / 冲水 / 故障 / 蓝牙链路."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import JomooCoordinator
from .entity import JomooEntity

# key, 名称, 设备类
SENSORS: list[tuple[str, str, BinarySensorDeviceClass | None]] = [
    ("on_seat", "着座", BinarySensorDeviceClass.OCCUPANCY),
    ("cover_open", "盖板打开", BinarySensorDeviceClass.OPENING),
    ("ring_open", "座圈打开", BinarySensorDeviceClass.OPENING),
    ("flushing", "正在冲水", BinarySensorDeviceClass.RUNNING),
    ("fault", "故障", BinarySensorDeviceClass.PROBLEM),
]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry,
                            async_add_entities: AddEntitiesCallback) -> None:
    coordinator: JomooCoordinator = hass.data[entry.domain][entry.entry_id]
    entities: list[BinarySensorEntity] = [
        JomooBinarySensor(coordinator, key, name, device_class)
        for key, name, device_class in SENSORS
    ]
    entities.append(JomooLinkSensor(coordinator))
    async_add_entities(entities)


class JomooBinarySensor(JomooEntity, BinarySensorEntity):
    def __init__(self, coordinator: JomooCoordinator, key: str, name: str,
                 device_class: BinarySensorDeviceClass | None) -> None:
        super().__init__(coordinator, key, name)
        self._key = key
        if device_class is not None:
            self._attr_device_class = device_class

    @property
    def is_on(self) -> bool | None:
        return self.coordinator.value(self._key)


class JomooLinkSensor(JomooEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = None

    def __init__(self, coordinator: JomooCoordinator) -> None:
        super().__init__(coordinator, "ble_link", "蓝牙连接")

    @property
    def is_on(self) -> bool:
        return self.coordinator.connected
