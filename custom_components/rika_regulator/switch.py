"""Switches of RIKA Regulator: main on/off, regulation, FireNet priority, boost."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from . import RikaConfigEntry
from .entity import RikaRegulatorEntity
from .regulator import RikaRegulator


@dataclass(frozen=True)
class SwitchSpec:
    key: str
    icon: str
    is_on: Callable[[RikaRegulator], bool]
    set_fn: Callable[[RikaRegulator, bool], Awaitable[None]]


SWITCHES = (
    SwitchSpec(
        "stove_on",
        "mdi:power",
        lambda r: r.enabled,
        lambda r, v: r.async_set_enabled(v),
    ),
    SwitchSpec(
        "regulation",
        "mdi:robot",
        lambda r: r.pilot,
        lambda r, v: r.async_set_pilot(v),
    ),
    SwitchSpec(
        "firenet_priority",
        "mdi:hand-back-right",
        lambda r: r.firenet,
        lambda r, v: r.async_set_firenet(v),
    ),
    SwitchSpec(
        "learned_stop",
        "mdi:stop-circle-outline",
        lambda r: r.learned_stop_enabled,
        lambda r, v: r.async_set_learned_stop(v),
    ),
    SwitchSpec(
        "preheat",
        "mdi:clock-start",
        lambda r: r.preheat_enabled,
        lambda r, v: r.async_set_preheat(v),
    ),
    SwitchSpec(
        "boost",
        "mdi:rocket-launch",
        lambda r: r.boost,
        lambda r, v: r.async_set_boost(v),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RikaConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the switches."""
    async_add_entities(RikaSwitch(entry.runtime_data, spec) for spec in SWITCHES)


class RikaSwitch(RikaRegulatorEntity, SwitchEntity):
    """A regulator switch."""

    def __init__(self, regulator: RikaRegulator, spec: SwitchSpec) -> None:
        super().__init__(regulator, spec.key)
        self._spec = spec
        self._attr_icon = spec.icon

    @property
    def is_on(self) -> bool:
        return self._spec.is_on(self._reg)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self._spec.key == "boost" and self._reg.boost:
            return {"ends_at": dt_util.utc_from_timestamp(self._reg.boost_until).isoformat()}
        return None

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._spec.set_fn(self._reg, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._spec.set_fn(self._reg, False)
