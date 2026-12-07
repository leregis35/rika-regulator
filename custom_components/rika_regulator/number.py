"""Setpoints and settings of RIKA Regulator."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.number import NumberDeviceClass, NumberEntity, NumberMode
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import RikaConfigEntry
from .entity import RikaRegulatorEntity
from .regulator import RikaRegulator


@dataclass(frozen=True)
class NumberSpec:
    key: str
    icon: str
    minimum: float
    maximum: float
    step: float
    unit: str | None
    config: bool = True
    temperature: bool = False


NUMBERS = (
    NumberSpec("setpoint_comfort", "mdi:home", 12, 28, 0.5, UnitOfTemperature.CELSIUS, False, True),
    NumberSpec("setpoint_eco", "mdi:weather-night", 10, 25, 0.5, UnitOfTemperature.CELSIUS, False, True),
    NumberSpec("setpoint_remote_work", "mdi:laptop", 12, 28, 0.5, UnitOfTemperature.CELSIUS, False, True),
    NumberSpec("setpoint_away", "mdi:bag-suitcase", 5, 20, 0.5, UnitOfTemperature.CELSIUS, False, True),
    NumberSpec("power_max", "mdi:fire", 45, 100, 5, PERCENTAGE),
    NumberSpec("power_min", "mdi:fire-off", 30, 80, 5, PERCENTAGE),
    NumberSpec("anticipation", "mdi:clock-fast", 0, 60, 5, UnitOfTime.MINUTES),
    NumberSpec("band", "mdi:arrow-expand-vertical", 0.2, 3, 0.1, UnitOfTemperature.CELSIUS),
    NumberSpec("hysteresis", "mdi:arrow-split-horizontal", 0.2, 2, 0.1, UnitOfTemperature.CELSIUS),
    NumberSpec("min_run", "mdi:timer-play-outline", 0, 120, 5, UnitOfTime.MINUTES),
    NumberSpec("min_off", "mdi:timer-pause-outline", 0, 120, 5, UnitOfTime.MINUTES),
    NumberSpec("startup_power", "mdi:fire-alert", 45, 100, 5, PERCENTAGE),
    NumberSpec("startup_duration", "mdi:timer-outline", 0, 30, 1, UnitOfTime.MINUTES),
    NumberSpec("relaunch_gap", "mdi:arrow-collapse-up", 0.5, 5, 0.1, UnitOfTemperature.CELSIUS),
    NumberSpec("relaunch_power", "mdi:fire-circle", 45, 100, 5, PERCENTAGE),
    NumberSpec("preheat_max_lead", "mdi:clock-start", 0.5, 6, 0.5, UnitOfTime.HOURS),
    NumberSpec("firenet_max_duration", "mdi:timer-sand", 0.5, 24, 0.5, UnitOfTime.HOURS),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RikaConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the numbers."""
    async_add_entities(RikaNumber(entry.runtime_data, spec) for spec in NUMBERS)


class RikaNumber(RikaRegulatorEntity, NumberEntity):
    """A setpoint or setting."""

    _attr_mode = NumberMode.BOX

    def __init__(self, regulator: RikaRegulator, spec: NumberSpec) -> None:
        super().__init__(regulator, spec.key)
        self._key = spec.key
        self._attr_icon = spec.icon
        self._attr_native_min_value = spec.minimum
        self._attr_native_max_value = spec.maximum
        self._attr_native_step = spec.step
        self._attr_native_unit_of_measurement = spec.unit
        if spec.config:
            self._attr_entity_category = EntityCategory.CONFIG
        if spec.temperature:
            self._attr_device_class = NumberDeviceClass.TEMPERATURE

    @property
    def native_value(self) -> float:
        return self._reg.get_number(self._key)

    async def async_set_native_value(self, value: float) -> None:
        await self._reg.async_set_number(self._key, value)
