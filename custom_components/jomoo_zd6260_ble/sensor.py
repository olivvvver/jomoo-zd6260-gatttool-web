"""传感器实体：工作状态 / 滤芯寿命 / 剩余时间 / 故障详情."""

from __future__ import annotations

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import JomooCoordinator
from .entity import JomooEntity
from .protocol import FAULT_TEXT


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry,
                            async_add_entities: AddEntitiesCallback) -> None:
    coordinator: JomooCoordinator = hass.data[entry.domain][entry.entry_id]
    async_add_entities(
        [
            JomooWorkStateSensor(coordinator),
            JomooFilterSensor(coordinator),
            JomooRemainTimeSensor(coordinator),
        ]
    )


class JomooWorkStateSensor(JomooEntity, SensorEntity):
    _attr_icon = "mdi:toilet"

    def __init__(self, coordinator: JomooCoordinator) -> None:
        super().__init__(coordinator, "work_state", "工作状态")

    @property
    def native_value(self) -> str:
        return self.coordinator.value("work_text")

    @property
    def extra_state_attributes(self) -> dict:
        raw_faults: dict = self.coordinator.value("faults") or {}
        return {
            "faults": [FAULT_TEXT.get(k, k) for k, v in raw_faults.items() if v] or [],
            "active": self.coordinator.value("active"),
        }


class JomooFilterSensor(JomooEntity, SensorEntity):
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:air-filter"

    def __init__(self, coordinator: JomooCoordinator) -> None:
        super().__init__(coordinator, "filter_level", "滤芯剩余")

    @property
    def native_value(self) -> float | None:
        return self.coordinator.value("filter_level")


class JomooRemainTimeSensor(JomooEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.SECONDS
    _attr_icon = "mdi:timer-outline"

    def __init__(self, coordinator: JomooCoordinator) -> None:
        super().__init__(coordinator, "remain_time", "剩余时间")

    @property
    def native_value(self) -> int | None:
        return self.coordinator.value("remain_time")
