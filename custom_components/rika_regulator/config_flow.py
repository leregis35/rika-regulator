"""Config flow for RIKA Regulator."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import selector

from . import logic
from .const import (
    CONF_BOOST_DURATION,
    CONF_CLIMATE,
    CONF_NOTIFICATIONS,
    CONF_OUTDOOR_TEMP,
    CONF_POWER,
    CONF_REMOTE_WORK_END,
    CONF_ROOM_TEMP,
    CONF_SCHEDULE,
    CONF_SCHEDULE_DAY,
    CONF_STATUS,
    DEFAULT_BOOST_DURATION,
    DEFAULT_NAME,
    DEFAULT_NOTIFICATIONS,
    DEFAULT_REMOTE_WORK_END,
    DOMAIN,
    SUGGEST_POWER_SUFFIX,
    SUGGEST_ROOM_TEMP_SUFFIX,
    SUGGEST_STATUS_SUFFIX,
)

ENTITY_KEYS = (CONF_POWER, CONF_STATUS, CONF_ROOM_TEMP, CONF_OUTDOOR_TEMP, CONF_SCHEDULE)


def suggest_entities(hass: HomeAssistant, climate_id: str) -> dict[str, str]:
    """Find the Rika Firenet entities on the same device as the climate."""
    registry = er.async_get(hass)
    climate = registry.async_get(climate_id)
    if climate is None or climate.device_id is None:
        return {}
    found: dict[str, str] = {}
    for entry in er.async_entries_for_device(registry, climate.device_id):
        entity_id = entry.entity_id
        if entity_id.startswith("number.") and entity_id.endswith(SUGGEST_POWER_SUFFIX):
            found.setdefault(CONF_POWER, entity_id)
        elif entity_id.startswith("sensor.") and entity_id.endswith(SUGGEST_STATUS_SUFFIX):
            found.setdefault(CONF_STATUS, entity_id)
        elif entity_id.startswith("sensor.") and entity_id.endswith(SUGGEST_ROOM_TEMP_SUFFIX):
            found.setdefault(CONF_ROOM_TEMP, entity_id)
    return found


def _optional(key: str, defaults: dict[str, Any]) -> vol.Optional:
    value = defaults.get(key)
    return vol.Optional(key, description={"suggested_value": value} if value else None)


def entities_schema(defaults: dict[str, Any]) -> vol.Schema:
    """Schema of the stove entities."""
    return vol.Schema(
        {
            vol.Required(CONF_POWER, default=defaults.get(CONF_POWER, vol.UNDEFINED)): (
                selector.EntitySelector(selector.EntitySelectorConfig(domain="number"))
            ),
            vol.Required(CONF_STATUS, default=defaults.get(CONF_STATUS, vol.UNDEFINED)): (
                selector.EntitySelector(selector.EntitySelectorConfig(domain="sensor"))
            ),
            vol.Required(
                CONF_ROOM_TEMP, default=defaults.get(CONF_ROOM_TEMP, vol.UNDEFINED)
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class="temperature")
            ),
            _optional(CONF_OUTDOOR_TEMP, defaults): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class="temperature")
            ),
            _optional(CONF_SCHEDULE, defaults): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    domain=["schedule", "input_boolean", "binary_sensor"]
                )
            ),
        }
    )


class RikaRegulatorConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for RIKA Regulator."""

    VERSION = 1

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Step 1: name and stove."""
        if user_input is not None:
            await self.async_set_unique_id(user_input[CONF_CLIMATE])
            self._abort_if_unique_id_configured()
            self._data = dict(user_input)
            return await self.async_step_entities()
        schema = vol.Schema(
            {
                vol.Required(CONF_NAME, default=DEFAULT_NAME): str,
                vol.Required(CONF_CLIMATE): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="climate")
                ),
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema)

    async def async_step_entities(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Step 2: stove entities (pre-filled from the Rika Firenet device)."""
        if user_input is not None:
            return self.async_create_entry(
                title=self._data[CONF_NAME], data={**self._data, **user_input}
            )
        defaults = suggest_entities(self.hass, self._data[CONF_CLIMATE])
        return self.async_show_form(
            step_id="entities", data_schema=entities_schema(defaults)
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Options flow."""
        return RikaRegulatorOptionsFlow()


class RikaRegulatorOptionsFlow(OptionsFlow):
    """Change the entities, options and built-in schedule."""

    def __init__(self) -> None:
        self._options: dict[str, Any] = {}

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Step 1: entities and options."""
        current = {**self.config_entry.data, **self.config_entry.options}
        if user_input is not None:
            # Optional entities removed by the user must be cleared.
            for key in (CONF_OUTDOOR_TEMP, CONF_SCHEDULE):
                user_input.setdefault(key, "")
            self._options = user_input
            return await self.async_step_schedule()
        schema = entities_schema(current).extend(
            {
                vol.Required(
                    CONF_REMOTE_WORK_END,
                    default=current.get(CONF_REMOTE_WORK_END, DEFAULT_REMOTE_WORK_END),
                ): selector.TimeSelector(),
                vol.Required(
                    CONF_BOOST_DURATION,
                    default=current.get(CONF_BOOST_DURATION, DEFAULT_BOOST_DURATION),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=5,
                        max=120,
                        step=5,
                        unit_of_measurement="min",
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
                vol.Required(
                    CONF_NOTIFICATIONS,
                    default=current.get(CONF_NOTIFICATIONS, DEFAULT_NOTIFICATIONS),
                ): selector.BooleanSelector(),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)

    async def async_step_schedule(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Step 2: built-in weekly schedule (comfort periods)."""
        current = {**self.config_entry.data, **self.config_entry.options}
        errors: dict[str, str] = {}
        if user_input is not None:
            days = {
                day: user_input.get(CONF_SCHEDULE_DAY.format(day), "") or ""
                for day in logic.DAYS
            }
            for day, text in days.items():
                try:
                    logic.parse_day(text)
                except ValueError:
                    errors[CONF_SCHEDULE_DAY.format(day)] = "invalid_schedule"
            if not errors:
                data = {**self._options}
                data.update({CONF_SCHEDULE_DAY.format(d): t for d, t in days.items()})
                return self.async_create_entry(data=data)
        defaults = user_input or current
        schema = vol.Schema(
            {
                vol.Optional(
                    CONF_SCHEDULE_DAY.format(day),
                    description={
                        "suggested_value": defaults.get(
                            CONF_SCHEDULE_DAY.format(day), logic.DEFAULT_SCHEDULE[day]
                        )
                    },
                ): selector.TextSelector()
                for day in logic.DAYS
            }
        )
        return self.async_show_form(
            step_id="schedule", data_schema=schema, errors=errors
        )
