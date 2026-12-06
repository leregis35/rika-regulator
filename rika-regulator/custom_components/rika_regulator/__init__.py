"""RIKA Regulator: smart regulation of a RIKA pellet stove (Rika Firenet)."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import PLATFORMS
from .regulator import RikaRegulator

type RikaConfigEntry = ConfigEntry[RikaRegulator]


async def async_setup_entry(hass: HomeAssistant, entry: RikaConfigEntry) -> bool:
    """Set up RIKA Regulator from a config entry."""
    regulator = RikaRegulator(hass, entry)
    await regulator.async_load()
    entry.runtime_data = regulator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    regulator.async_start()
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: RikaConfigEntry) -> bool:
    """Unload a config entry."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.async_unload()
    return unloaded


async def _async_update_listener(hass: HomeAssistant, entry: RikaConfigEntry) -> None:
    """Reload when the options change."""
    await hass.config_entries.async_reload(entry.entry_id)
