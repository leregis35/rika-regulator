"""Heating mode select of RIKA Regulator."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import RikaConfigEntry
from .entity import RikaRegulatorEntity
from .logic import MODE_SELECT_OPTIONS


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RikaConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the mode select."""
    async_add_entities([RikaModeSelect(entry.runtime_data, "mode")])


class RikaModeSelect(RikaRegulatorEntity, SelectEntity):
    """Auto (schedule), Comfort, Eco, Remote work, Away."""

    _attr_options = MODE_SELECT_OPTIONS
    _attr_icon = "mdi:home-thermometer"

    @property
    def current_option(self) -> str:
        return self._reg.mode

    async def async_select_option(self, option: str) -> None:
        await self._reg.async_set_mode(option)
