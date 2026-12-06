"""Base entity for RIKA Regulator."""

from __future__ import annotations

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, SIGNAL_UPDATE
from .regulator import RikaRegulator


class RikaRegulatorEntity(Entity):
    """Entity bound to a regulator, refreshed on each evaluation."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, regulator: RikaRegulator, key: str) -> None:
        self._reg = regulator
        self._attr_translation_key = key
        self._attr_unique_id = f"{regulator.entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, regulator.entry.entry_id)},
            name=f"{regulator.name} Regulator",
            manufacturer="RIKA Regulator",
            model="Pellet stove regulation",
            entry_type=DeviceEntryType.SERVICE,
        )

    async def async_added_to_hass(self) -> None:
        """Subscribe to regulator updates."""
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                SIGNAL_UPDATE.format(self._reg.entry.entry_id),
                self._handle_update,
            )
        )

    @callback
    def _handle_update(self) -> None:
        self.async_write_ha_state()
