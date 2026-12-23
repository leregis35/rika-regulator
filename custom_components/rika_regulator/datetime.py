"""Return date of the Away mode."""

from __future__ import annotations

from datetime import datetime

from homeassistant.components.datetime import DateTimeEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import RikaConfigEntry
from .entity import RikaRegulatorEntity
from .regulator import RikaRegulator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RikaConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the return date entity."""
    async_add_entities([RikaAwayReturn(entry.runtime_data)])


class RikaAwayReturn(RikaRegulatorEntity, DateTimeEntity):
    """When the Away mode ends and the schedule (Auto) takes over again."""

    _attr_icon = "mdi:home-import-outline"

    def __init__(self, regulator: RikaRegulator) -> None:
        super().__init__(regulator, "away_return")

    @property
    def native_value(self) -> datetime | None:
        return self._reg.away_return

    async def async_set_value(self, value: datetime) -> None:
        await self._reg.async_set_away_return(value)
