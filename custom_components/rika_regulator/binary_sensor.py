"""Comfort period binary sensor of RIKA Regulator."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import RikaConfigEntry
from .entity import RikaRegulatorEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RikaConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the comfort period sensor."""
    async_add_entities([RikaComfortPeriod(entry.runtime_data, "comfort_period")])


class RikaComfortPeriod(RikaRegulatorEntity, BinarySensorEntity):
    """On during a comfort period of the schedule."""

    _attr_icon = "mdi:calendar-clock"

    @property
    def is_on(self) -> bool | None:
        return self._reg.comfort_period

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        nxt = self._reg.next_change
        return {
            "next_change": nxt.isoformat() if nxt else None,
            "source": "entity" if self._reg.schedule_id else "built_in",
        }
