"""Sensors of RIKA Regulator."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from . import RikaConfigEntry
from .const import REGULATION_STATES
from .entity import RikaRegulatorEntity
from .regulator import RikaRegulator


@dataclass(frozen=True)
class SensorSpec:
    key: str
    icon: str | None
    value: Callable[[RikaRegulator], Any]
    unit: str | None = None
    device_class: SensorDeviceClass | None = None
    measurement: bool = True
    attributes: Callable[[RikaRegulator], dict[str, Any]] | None = None


def _setpoint_attributes(reg: RikaRegulator) -> dict[str, Any]:
    if reg.setpoint is None:
        return {"mode": reg.effective_mode, "preheat": reg.preheating}
    return {
        "mode": reg.effective_mode,
        "preheat": reg.preheating,
        "low_threshold": round(reg.setpoint - reg.settings.hysteresis, 2),
        "high_threshold": round(reg.setpoint + reg.settings.hysteresis, 2),
    }


def _learning_attributes(reg: RikaRegulator) -> dict[str, Any]:
    return {
        "samples": len(reg.rise_samples),
        "ignition_delay_min": reg.learned_lag,
        "last_rises": [
            {
                "date": dt_util.utc_from_timestamp(s.timestamp).isoformat(),
                "rate": s.rate,
                "outdoor": s.outdoor,
                "start_temp": s.start_temp,
                "lag_min": s.lag_min,
            }
            for s in reg.rise_samples[-5:]
        ],
    }


def _stop_attributes(reg: RikaRegulator) -> dict[str, Any]:
    return {
        "samples": len(reg.stop_samples),
        "applied_offset": reg.applied_stop_offset,
        "enabled": reg.learned_stop_enabled,
        "last_stops": [
            {
                "date": dt_util.utc_from_timestamp(s.timestamp).isoformat(),
                "rise": s.rise,
                "outdoor": s.outdoor,
            }
            for s in reg.stop_samples[-5:]
        ],
    }


SENSORS = (
    SensorSpec(
        "active_setpoint",
        "mdi:thermometer-check",
        lambda r: r.setpoint,
        UnitOfTemperature.CELSIUS,
        SensorDeviceClass.TEMPERATURE,
        attributes=_setpoint_attributes,
    ),
    SensorSpec(
        "calculated_power",
        "mdi:fire",
        lambda r: r.calculated_power,
        PERCENTAGE,
    ),
    SensorSpec(
        "predicted_temperature",
        "mdi:thermometer-chevron-up",
        lambda r: r.predicted,
        UnitOfTemperature.CELSIUS,
        SensorDeviceClass.TEMPERATURE,
    ),
    SensorSpec(
        "temperature_rate",
        "mdi:chart-line-variant",
        lambda r: r.rate,
        "°C/h",
        attributes=lambda r: {"outdoor_temperature": r.outdoor_temp},
    ),
    SensorSpec(
        "learned_heating_rate",
        "mdi:school",
        lambda r: r.learned_rate,
        "°C/h",
        attributes=_learning_attributes,
    ),
    SensorSpec(
        "post_stop_rise",
        "mdi:thermometer-plus",
        lambda r: r.learned_stop_rise,
        UnitOfTemperature.CELSIUS,
        attributes=_stop_attributes,
    ),
    SensorSpec(
        "anticipated_start",
        "mdi:clock-start",
        lambda r: r.preheat_start,
        device_class=SensorDeviceClass.TIMESTAMP,
        measurement=False,
        attributes=lambda r: {
            "enabled": r.preheat_enabled,
            "preheating": r.preheating,
            "duration_min": r.preheat_minutes,
        },
    ),
    SensorSpec(
        "regulation_state",
        "mdi:information-outline",
        lambda r: r.regulation_state,
        device_class=SensorDeviceClass.ENUM,
        measurement=False,
        attributes=lambda r: {"stove_status": r.status, "last_decision": r.last_reason},
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RikaConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the sensors."""
    async_add_entities(RikaSensor(entry.runtime_data, spec) for spec in SENSORS)


class RikaSensor(RikaRegulatorEntity, SensorEntity):
    """A regulator sensor."""

    def __init__(self, regulator: RikaRegulator, spec: SensorSpec) -> None:
        super().__init__(regulator, spec.key)
        self._spec = spec
        self._attr_icon = spec.icon
        self._attr_native_unit_of_measurement = spec.unit
        self._attr_device_class = spec.device_class
        if spec.device_class == SensorDeviceClass.ENUM:
            self._attr_options = REGULATION_STATES
        if spec.measurement:
            self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> Any:
        return self._spec.value(self._reg)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        return self._spec.attributes(self._reg) if self._spec.attributes else None
