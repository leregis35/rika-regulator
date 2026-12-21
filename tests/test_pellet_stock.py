"""Tests of the pellet stock package (examples/pellet_stock) and its dashboard card."""

from __future__ import annotations

import asyncio
import pathlib
import re
from datetime import timedelta

import pytest
import yaml
from homeassistant.core import Context, HomeAssistant
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

EXAMPLES = pathlib.Path(__file__).parents[1] / "examples"
COUNTER = "sensor.my_stove_my_stove_stove_consumption"


@pytest.mark.parametrize("lang", ["en", "fr", "de"])
async def test_pellet_stock_package(hass: HomeAssistant, hass_admin_user, lang: str) -> None:
    config = yaml.safe_load(
        (EXAMPLES / "pellet_stock" / f"pellet_stock_{lang}.yaml").read_text(encoding="utf-8")
    )
    alerts: list[str] = []

    async def notify(call) -> None:
        alerts.append(call.data["message"])

    hass.services.async_register("notify", "persistent_notification", notify)
    hass.states.async_set(COUNTER, "5000")
    for domain in ("input_number", "input_button", "template", "automation"):
        assert await async_setup_component(hass, domain, {domain: config[domain]})
    await hass.async_start()

    async def settle() -> None:
        await hass.async_block_till_done()
        await asyncio.sleep(0.05)
        await hass.async_block_till_done()

    async def press(button: str) -> None:
        await hass.services.async_call(
            "input_button", "press", {"entity_id": f"input_button.{button}"},
            blocking=True, context=Context(user_id=hass_admin_user.id),
        )
        await settle()

    async def set_number(name: str, value: float) -> None:
        await hass.services.async_call(
            "input_number", "set_value", {"entity_id": f"input_number.{name}", "value": value},
            blocking=True, context=Context(user_id=hass_admin_user.id),
        )
        await settle()

    async def burn_to(value: float) -> None:
        hass.states.async_set(COUNTER, str(value))
        await settle()

    def number(entity_id: str) -> float:
        return float(hass.states.get(entity_id).state)

    await settle()
    stock = "sensor.pellets_remaining"
    assert hass.states.get(stock).state == "unavailable"
    await press("pellets_bag")
    assert hass.states.get(stock).state == "unavailable"

    # First full hopper, then its counter corrected by hand
    await press("pellets_full")
    assert number(stock) == 40
    await set_number("pellets_counter_at_full", 4998)
    assert number(stock) == 38

    # The level goes down with the consumption, a bag brings it up
    await burn_to(5018)
    assert number(stock) == 20
    await press("pellets_bag")
    assert number(stock) == 35

    # Calibration used from 60 kg
    await set_number("pellets_poured", 21.4)
    await press("pellets_full")
    assert number(stock) == 40
    assert number("sensor.pellets_factor") == 1
    for counter in (5046, 5074):
        await burn_to(counter)
        await set_number("pellets_poured", 30)
        await press("pellets_full")
    factor = number("sensor.pellets_factor")
    assert factor == round(81.4 / 76, 3)
    await burn_to(5084)
    assert number(stock) == pytest.approx(40 - 10 * factor, abs=0.06)

    # Poured weight forgotten: refill saved, calibration untouched
    assert not alerts
    await press("pellets_full")
    assert len(alerts) == 1
    assert number(stock) == 40
    assert number("sensor.pellets_factor") == factor

    # Low level alert at 30 %
    await press("pellets_reset_calibration")
    assert number("sensor.pellets_factor") == 1
    await burn_to(5112)
    assert number("sensor.pellets_level") == 30
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=6))
    await settle()
    assert len(alerts) == 2

    # Smaller hopper
    await set_number("pellets_capacity", 26)
    await press("pellets_full")
    assert number(stock) == 26

    # Every helper used by the dashboard exists
    text = (EXAMPLES / f"dashboard-rika-{lang}.yaml").read_text(encoding="utf-8")
    used = set(re.findall(r"(?:sensor|input_number|input_button)\.pellets_[a-z_]+", text))
    assert used
    assert used <= {s.entity_id for s in hass.states.async_all()}
