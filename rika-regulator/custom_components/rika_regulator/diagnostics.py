"""Diagnostics for RIKA Regulator."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from . import RikaConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: RikaConfigEntry
) -> dict[str, Any]:
    """Return diagnostics (no personal data: only entity ids and values)."""
    return {
        "options": {**entry.data, **entry.options},
        "regulator": entry.runtime_data.diagnostics(),
    }
