"""Battery + steps sensors for a MoYoung watch."""
from __future__ import annotations

from homeassistant.components.sensor import (SensorDeviceClass, SensorEntity,
                                             SensorStateClass)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import MoyoungCoordinator

SENSORS = (
    ("battery", "Battery", PERCENTAGE, SensorDeviceClass.BATTERY,
     SensorStateClass.MEASUREMENT, EntityCategory.DIAGNOSTIC, "mdi:watch"),
    ("steps", "Steps", "steps", None, SensorStateClass.TOTAL_INCREASING, None, "mdi:shoe-print"),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: MoyoungCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        MoyoungSensor(coordinator, entry, *spec) for spec in SENSORS
    )


class MoyoungSensor(CoordinatorEntity[MoyoungCoordinator], SensorEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator, entry, key, name, unit, device_class,
                 state_class, category, icon) -> None:
        super().__init__(coordinator)
        self._key = key
        self._attr_name = name
        self._attr_unique_id = f"{coordinator.address}_{key}"
        self._attr_native_unit_of_measurement = unit
        self._attr_device_class = device_class
        self._attr_state_class = state_class
        self._attr_entity_category = category
        self._attr_icon = icon
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.address)},
            name=entry.title,
            manufacturer="MoYoung",
            model="MOYOUNG-V2",
        )

    @property
    def native_value(self):
        return (self.coordinator.data or {}).get(self._key)
