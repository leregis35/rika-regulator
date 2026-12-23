"""Integration tests: config flow, setup, start command, FireNet detection."""

from __future__ import annotations

import time

from dataclasses import replace
from unittest.mock import patch

from homeassistant import config_entries
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_mock_service,
)

from custom_components.rika_regulator.const import (
    CONF_CLIMATE,
    CONF_POWER,
    CONF_ROOM_TEMP,
    CONF_STATUS,
    DOMAIN,
)

CLIMATE = "climate.stove"
POWER = "number.stove_heating_power"
STATUS = "sensor.stove_stove_status"
ROOM = "sensor.stove_room_temperature"

DATA = {
    CONF_NAME: "RIKA",
    CONF_CLIMATE: CLIMATE,
    CONF_POWER: POWER,
    CONF_STATUS: STATUS,
    CONF_ROOM_TEMP: ROOM,
}


def set_stove(hass: HomeAssistant, *, hvac="off", preset="none", power=50,
              status="stove_off", room=20.0) -> None:
    hass.states.async_set(CLIMATE, hvac, {"preset_mode": preset, "target_temp_step": 1})
    hass.states.async_set(POWER, str(power))
    hass.states.async_set(STATUS, status)
    hass.states.async_set(ROOM, str(room), {"device_class": "temperature"})


async def setup_entry(hass: HomeAssistant, mode: str = "comfort") -> MockConfigEntry:
    """Set up the entry. Tests use the Comfort mode by default so that they
    do not depend on the time of day (built-in schedule)."""
    entry = MockConfigEntry(domain=DOMAIN, data=DATA, unique_id=CLIMATE)
    entry.add_to_hass(hass)
    with patch("custom_components.rika_regulator.regulator.COMMAND_DELAY_S", 0):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        entry.runtime_data.mode = mode
        await entry.runtime_data.async_evaluate()
        await hass.async_block_till_done()
    return entry


async def test_config_flow_suggests_rika_entities(hass: HomeAssistant) -> None:
    config_entry = MockConfigEntry(domain="rika_firenet")
    config_entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=config_entry.entry_id, identifiers={("rika_firenet", "1")}
    )
    registry = er.async_get(hass)
    for domain, object_id in (
        ("climate", "pce_de_vie"),
        ("number", "pce_de_vie_heating_power"),
        ("sensor", "pce_de_vie_pce_de_vie_stove_status"),
        ("sensor", "pce_de_vie_pce_de_vie_room_temperature"),
    ):
        registry.async_get_or_create(
            domain, "rika_firenet", object_id, suggested_object_id=object_id,
            device_id=device.id, config_entry=config_entry,
        )

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_NAME: "RIKA", CONF_CLIMATE: "climate.pce_de_vie"}
    )
    assert result["step_id"] == "entities"
    schema = result["data_schema"].schema
    defaults = {str(k): k.default() for k in schema if callable(getattr(k, "default", None))}
    assert defaults[CONF_POWER] == "number.pce_de_vie_heating_power"
    assert defaults[CONF_STATUS] == "sensor.pce_de_vie_pce_de_vie_stove_status"
    assert defaults[CONF_ROOM_TEMP] == "sensor.pce_de_vie_pce_de_vie_room_temperature"

    with patch("custom_components.rika_regulator.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_POWER: "number.pce_de_vie_heating_power",
                CONF_STATUS: "sensor.pce_de_vie_pce_de_vie_stove_status",
                CONF_ROOM_TEMP: "sensor.pce_de_vie_pce_de_vie_room_temperature",
            },
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_CLIMATE] == "climate.pce_de_vie"


async def test_setup_creates_entities(hass: HomeAssistant) -> None:
    set_stove(hass)
    entry = await setup_entry(hass)
    states = [s.entity_id for s in hass.states.async_all() if "regulator" in s.entity_id]
    assert "switch.rika_regulator_regulation" in states
    assert "select.rika_regulator_mode" in states
    assert "number.rika_regulator_comfort_setpoint" in states
    assert "sensor.rika_regulator_calculated_power" in states
    assert hass.states.get("switch.rika_regulator_regulation").state == "off"
    assert hass.states.get("sensor.rika_regulator_active_setpoint").state == "21.0"
    assert hass.states.get("sensor.rika_regulator_regulation_state").state == "disabled"
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_start_when_cold(hass: HomeAssistant) -> None:
    set_stove(hass, room=20.0)
    entry = await setup_entry(hass)
    reg = entry.runtime_data
    # mocks after setup: loading our number platform registers the real service
    set_numbers = async_mock_service(hass, "number", "set_value")
    set_hvac = async_mock_service(hass, "climate", "set_hvac_mode")
    set_preset = async_mock_service(hass, "climate", "set_preset_mode")

    with patch("custom_components.rika_regulator.regulator.COMMAND_DELAY_S", 0):
        await hass.services.async_call(
            "switch", "turn_on", {"entity_id": "switch.rika_regulator_regulation"},
            blocking=True,
        )
        # pilot on -> resync on the real state, then stove off and 20.0 <= 20.5 -> start
        await hass.async_block_till_done()

    assert [c.data["value"] for c in set_numbers] == [100]
    assert [c.data["hvac_mode"] for c in set_hvac] == ["heat"]
    assert [c.data["preset_mode"] for c in set_preset] == ["none"]
    assert reg.memory.expected_mode == "heat"
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_firenet_change_is_detected(hass: HomeAssistant) -> None:
    async_mock_service(hass, "number", "set_value")
    set_stove(hass, hvac="heat", power=60, status="running", room=21.0)
    entry = await setup_entry(hass)
    reg = entry.runtime_data
    await reg.async_set_pilot(True)
    reg.memory = replace(reg.memory, last_command=0, last_power_command=0)

    # Power changed outside HA (FireNet app)
    hass.states.async_set(POWER, "90")
    await hass.async_block_till_done()
    await reg.async_evaluate()
    await hass.async_block_till_done()

    assert reg.firenet
    assert hass.states.get("switch.rika_regulator_firenet_priority").state == "on"
    assert hass.states.get("sensor.rika_regulator_regulation_state").state == "firenet_priority"

    # A mode change in HA gives control back
    await hass.services.async_call(
        "select", "select_option",
        {"entity_id": "select.rika_regulator_mode", "option": "eco"}, blocking=True,
    )
    assert not reg.firenet
    assert reg.memory.expected_power == 90  # resynced on the real state
    assert hass.states.get("sensor.rika_regulator_active_setpoint").state == "18.0"
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_disable_hands_back_to_comfort(hass: HomeAssistant) -> None:
    set_temp = async_mock_service(hass, "climate", "set_temperature")
    set_preset = async_mock_service(hass, "climate", "set_preset_mode")
    async_mock_service(hass, "number", "set_value")
    set_stove(hass, hvac="heat", power=60, status="running", room=21.0)
    entry = await setup_entry(hass)
    reg = entry.runtime_data
    await reg.async_set_pilot(True)
    with patch("custom_components.rika_regulator.regulator.COMMAND_DELAY_S", 0):
        await reg.async_set_pilot(False)
    assert set_temp[-1].data["temperature"] == 21.0
    assert set_preset[-1].data["preset_mode"] == "comfort"
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_example_dashboards_use_existing_entities(hass: HomeAssistant) -> None:
    import pathlib
    import re

    set_stove(hass)
    entry = await setup_entry(hass)
    existing = {s.entity_id for s in hass.states.async_all()}
    for path in pathlib.Path(__file__).parents[1].joinpath("examples").glob("*.yaml"):
        text = path.read_text(encoding="utf-8")
        used = set(re.findall(r"[a-z_]+\.rika_regulator_[a-z_]+", text))
        assert used, path
        assert used <= existing, (path.name, sorted(used - existing))
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_builtin_schedule_drives_auto_mode(hass: HomeAssistant, freezer) -> None:
    from homeassistant.util import dt as dt_util

    set_stove(hass)
    freezer.move_to(dt_util.as_utc(dt_util.parse_datetime("2026-12-07T07:00:00").replace(tzinfo=dt_util.get_default_time_zone())))
    entry = await setup_entry(hass, mode="auto")
    reg = entry.runtime_data
    await reg.async_evaluate()
    await hass.async_block_till_done()
    assert hass.states.get("binary_sensor.rika_regulator_comfort_period").state == "on"
    assert hass.states.get("sensor.rika_regulator_active_setpoint").state == "21.0"
    nxt = hass.states.get("binary_sensor.rika_regulator_comfort_period").attributes["next_change"]
    assert "08:30" in nxt

    freezer.move_to(dt_util.as_utc(dt_util.parse_datetime("2026-12-07T10:00:00").replace(tzinfo=dt_util.get_default_time_zone())))
    await reg.async_evaluate()
    await hass.async_block_till_done()
    assert hass.states.get("binary_sensor.rika_regulator_comfort_period").state == "off"
    assert hass.states.get("sensor.rika_regulator_active_setpoint").state == "18.0"
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_options_flow_schedule_validation(hass: HomeAssistant) -> None:
    set_stove(hass)
    entry = await setup_entry(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["step_id"] == "init"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            CONF_POWER: POWER,
            CONF_STATUS: STATUS,
            CONF_ROOM_TEMP: ROOM,
            "remote_work_end": "17:30:00",
            "boost_duration": 30,
            "notifications": True,
        },
    )
    assert result["step_id"] == "schedule"
    days = {f"schedule_{d}": "06:00-08:30" for d in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {**days, "schedule_wed": "08:00-07:00"}
    )
    assert result["errors"] == {"schedule_wed": "invalid_schedule"}
    with patch("custom_components.rika_regulator.regulator.COMMAND_DELAY_S", 0):
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {**days, "schedule_sun": ""}
        )
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["schedule_sun"] == ""
    assert entry.options["schedule_mon"] == "06:00-08:30"
    assert await hass.config_entries.async_unload(entry.entry_id)


def _local(text: str):
    from homeassistant.util import dt as dt_util

    return dt_util.as_utc(
        dt_util.parse_datetime(text).replace(tzinfo=dt_util.get_default_time_zone())
    )


async def test_passive_learning_with_regulation_off(hass: HomeAssistant, freezer) -> None:
    """A rise and a stop driven by someone else (YAML package) are learned."""
    freezer.move_to(_local("2026-12-08T05:30:00"))
    set_stove(hass, status="stove_off", room=18.0)
    entry = await setup_entry(hass)  # comfort mode: setpoint 21, target 20.8
    reg = entry.runtime_data
    assert not reg.pilot

    hass.states.async_set(STATUS, "ignition_on")
    await hass.async_block_till_done()
    temp = 18.0
    for minute in range(1, 200):
        freezer.tick(60)
        status = "ignition_on" if minute < 12 else "running"
        if minute >= 30:
            temp = round(18.1 + (minute - 30) * 1.2 / 60, 2)
        hass.states.async_set(STATUS, status)
        hass.states.async_set(ROOM, str(min(temp, 21.5)), {"device_class": "temperature"})
        hass.states.async_set(POWER, "100" if minute < 90 else "60")
        await hass.async_block_till_done()
        reg._track_rise()
    assert len(reg.rise_samples) == 1
    sample = reg.rise_samples[0]
    assert abs(sample.rate - 1.2) < 0.1
    assert 33 <= sample.lag_min <= 37  # +0.2 °C reached ~5 min after the first gain
    assert sample.method == 2

    # Stop at 21.5, the room keeps rising to 21.9 then cools down
    hass.states.async_set(ROOM, "21.5", {"device_class": "temperature"})
    hass.states.async_set(STATUS, "burn_off")
    await hass.async_block_till_done()
    for value in ([21.6, 21.7, 21.8, 21.9, 21.9, 21.8, 21.7, 21.6, 21.5] + [21.5] * 30):
        freezer.tick(180)
        hass.states.async_set(ROOM, str(value), {"device_class": "temperature"})
        hass.states.async_set(STATUS, "stove_off")
        await hass.async_block_till_done()
        reg._track_stop()
    assert len(reg.stop_samples) == 1
    assert reg.stop_samples[0].rise == 0.4

    await reg.async_evaluate()
    await hass.async_block_till_done()
    state = hass.states.get("sensor.rika_regulator_learned_heating_rate")
    assert state.attributes["samples"] == 1
    assert abs(float(state.state) - 1.2) < 0.1
    stop = hass.states.get("sensor.rika_regulator_learned_rise_after_stop")
    assert float(stop.state) == 0.4 and stop.attributes["applied_offset"] == 0.4
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_old_rise_samples_are_dropped(hass: HomeAssistant, hass_storage) -> None:
    hass_storage["rika_regulator.test_entry"] = {
        "version": 1,
        "key": "rika_regulator.test_entry",
        "data": {"rise_samples": [
            {"timestamp": 1, "rate": 0.9, "lag_min": 30, "outdoor": 5, "start_temp": 18},
            {"timestamp": 2, "rate": 1.3, "lag_min": 30, "outdoor": 5, "start_temp": 18, "method": 2},
        ]},
    }
    set_stove(hass)
    entry = MockConfigEntry(domain=DOMAIN, data=DATA, unique_id=CLIMATE, entry_id="test_entry")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert [s.rate for s in entry.runtime_data.rise_samples] == [1.3]
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_anticipated_start(hass: HomeAssistant, freezer) -> None:
    from homeassistant.util import dt as dt_util

    # Monday 03:30, eco period, next comfort at 06:00, room 18 °C, default
    # learning (1 °C/h, 20 min lag): 20.8 °C needs 188 min -> capped 3 h -> 03:00
    freezer.move_to(_local("2026-12-07T03:30:00"))
    set_stove(hass, room=18.0)
    entry = await setup_entry(hass, mode="auto")
    reg = entry.runtime_data
    start = hass.states.get("sensor.rika_regulator_anticipated_start_time")
    assert reg.preheat_start.astimezone(dt_util.get_default_time_zone()).strftime("%H:%M") == "03:00"
    assert start.state not in ("unknown", "unavailable")
    assert hass.states.get("sensor.rika_regulator_active_setpoint").state == "18.0"

    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": "switch.rika_regulator_anticipated_start"},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert reg.preheating
    sp = hass.states.get("sensor.rika_regulator_active_setpoint")
    assert sp.state == "21.0" and sp.attributes["preheat"] is True

    # Latched even if the room warms up before 06:00
    hass.states.async_set(ROOM, "20.9", {"device_class": "temperature"})
    freezer.move_to(_local("2026-12-07T05:00:00"))
    await reg.async_evaluate()
    assert reg.preheating

    # Comfort period: no more preheat, comfort from the schedule
    freezer.move_to(_local("2026-12-07T06:01:00"))
    await reg.async_evaluate()
    assert not reg.preheating and reg.comfort_period
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_setpoint_step_is_0_1(hass: HomeAssistant) -> None:
    set_stove(hass)
    entry = await setup_entry(hass)
    state = hass.states.get("number.rika_regulator_comfort_setpoint")
    assert state.attributes["step"] == 0.1
    await hass.services.async_call(
        "number", "set_value",
        {"entity_id": "number.rika_regulator_comfort_setpoint", "value": 21.200000000000003},
        blocking=True,
    )
    assert hass.states.get("number.rika_regulator_comfort_setpoint").state == "21.2"
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_schedule_entity_blocks_with_mode(hass: HomeAssistant, freezer) -> None:
    """Schedule helper on 24/7 with a "mode" in each block (user setup, 13 Dec):
    only the "confort" blocks are comfort periods."""
    from homeassistant.setup import async_setup_component
    from homeassistant.util import dt as dt_util

    from custom_components.rika_regulator.const import CONF_SCHEDULE

    def at(text: str):
        return dt_util.as_utc(
            dt_util.parse_datetime(text).replace(tzinfo=dt_util.get_default_time_zone())
        )

    night = {"mode": "nuit_absence"}
    comfort = {"mode": "confort"}
    freezer.move_to(at("2026-12-12T23:30:00"))  # Saturday
    assert await async_setup_component(
        hass,
        "schedule",
        {
            "schedule": {
                "planning": {
                    "name": "Planning",
                    "saturday": [
                        {"from": "00:00:00", "to": "06:00:00", "data": night},
                        {"from": "06:00:00", "to": "23:00:00", "data": comfort},
                        {"from": "23:00:00", "to": "24:00:00", "data": night},
                    ],
                    "sunday": [
                        {"from": "00:00:00", "to": "07:00:00", "data": night},
                        {"from": "07:00:00", "to": "22:30:00", "data": comfort},
                        {"from": "22:30:00", "to": "24:00:00", "data": night},
                    ],
                }
            }
        },
    )
    await hass.async_block_till_done()
    assert hass.states.get("schedule.planning").state == "on"

    set_stove(hass, room=21.0)
    entry = MockConfigEntry(
        domain=DOMAIN, data=DATA, unique_id=CLIMATE,
        options={CONF_SCHEDULE: "schedule.planning"},
    )
    entry.add_to_hass(hass)
    with patch("custom_components.rika_regulator.regulator.COMMAND_DELAY_S", 0):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        reg = entry.runtime_data
        reg.mode = "auto"
        await reg._refresh_ha_schedule()
        await reg.async_evaluate()
        await hass.async_block_till_done()

    period = hass.states.get("binary_sensor.rika_regulator_comfort_period")
    assert period.state == "off"
    assert period.attributes["source"] == "entity_blocks"
    assert "07:00" in period.attributes["next_change"]
    assert hass.states.get("sensor.rika_regulator_active_setpoint").state == "18.0"

    freezer.move_to(at("2026-12-13T07:40:00"))
    await reg.async_evaluate()
    await hass.async_block_till_done()
    assert hass.states.get("binary_sensor.rika_regulator_comfort_period").state == "on"
    assert hass.states.get("sensor.rika_regulator_active_setpoint").state == "21.0"
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_main_switch_off_stops_everything(hass: HomeAssistant) -> None:
    """Main on/off switch: off = stove off and no start, even cold; on = back."""
    set_stove(hass, hvac="heat", preset="none", power=60, status="running", room=21.0)
    entry = await setup_entry(hass)
    reg = entry.runtime_data
    reg.pilot = True
    reg.memory = replace(reg.memory, expected_mode="heat", expected_power=60, last_stop=0.0)
    set_numbers = async_mock_service(hass, "number", "set_value")
    set_hvac = async_mock_service(hass, "climate", "set_hvac_mode")
    set_preset = async_mock_service(hass, "climate", "set_preset_mode")

    with patch("custom_components.rika_regulator.regulator.COMMAND_DELAY_S", 0):
        await hass.services.async_call(
            "switch", "turn_off", {"entity_id": "switch.rika_regulator_on_off"},
            blocking=True,
        )
        await hass.async_block_till_done()
    assert [c.data["hvac_mode"] for c in set_hvac] == ["off"]
    assert hass.states.get("switch.rika_regulator_on_off").state == "off"
    assert hass.states.get("sensor.rika_regulator_regulation_state").state == "stopped"

    # Cold room, stove off: nothing is started while the main switch is off.
    set_stove(hass, room=17.0)
    reg.memory = replace(reg.memory, last_stop=0.0)
    with patch("custom_components.rika_regulator.regulator.COMMAND_DELAY_S", 0):
        await reg.async_evaluate()
        await hass.async_block_till_done()
    assert len(set_hvac) == 1 and not set_numbers and not set_preset

    # Back on: the regulation starts the stove (after the minimum off time).
    with patch("custom_components.rika_regulator.regulator.COMMAND_DELAY_S", 0):
        await hass.services.async_call(
            "switch", "turn_on", {"entity_id": "switch.rika_regulator_on_off"},
            blocking=True,
        )
        await hass.async_block_till_done()
        reg.memory = replace(reg.memory, last_stop=0.0)
        await reg.async_evaluate()
        await hass.async_block_till_done()
    assert [c.data["hvac_mode"] for c in set_hvac] == ["off", "heat"]
    assert [c.data["value"] for c in set_numbers] == [100]
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_main_switch_on_without_regulation_uses_stove_comfort(hass: HomeAssistant) -> None:
    set_stove(hass, room=19.0)
    entry = await setup_entry(hass)
    reg = entry.runtime_data
    assert reg.pilot is False
    reg.enabled = False
    set_hvac = async_mock_service(hass, "climate", "set_hvac_mode")
    set_preset = async_mock_service(hass, "climate", "set_preset_mode")
    set_temp = async_mock_service(hass, "climate", "set_temperature")
    with patch("custom_components.rika_regulator.regulator.COMMAND_DELAY_S", 0):
        await reg.async_set_enabled(True)
        await hass.async_block_till_done()
    assert [c.data["temperature"] for c in set_temp] == [21.0]
    assert [c.data["preset_mode"] for c in set_preset] == ["comfort"]
    assert [c.data["hvac_mode"] for c in set_hvac] == ["heat"]
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_away_firenet_priority_lasts_24h(hass: HomeAssistant, freezer) -> None:
    """Away mode: a FireNet change keeps priority across schedule changes and
    the usual 3 h limit, but Home Assistant takes over again after 24 h."""
    freezer.move_to(_local("2026-12-07T07:00:00"))  # Monday, comfort period
    set_stove(hass, room=15.0)
    entry = await setup_entry(hass, mode="away")
    reg = entry.runtime_data
    reg.firenet = True
    reg.firenet_since = time.time()

    freezer.move_to(_local("2026-12-07T10:30:00"))  # schedule changed, 3.5 h later
    await reg.async_evaluate()
    assert reg.firenet

    freezer.move_to(_local("2026-12-08T07:01:00"))  # 24 h later
    await reg.async_evaluate()
    assert not reg.firenet
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_away_return_date_switches_back_to_auto(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(_local("2026-12-07T10:00:00"))  # Monday, eco period
    set_stove(hass, room=15.0)
    entry = await setup_entry(hass, mode="away")
    reg = entry.runtime_data
    reg.firenet = True
    reg.firenet_since = time.time()
    await hass.services.async_call(
        "datetime", "set_value",
        {"entity_id": "datetime.rika_regulator_away_return", "datetime": "2026-12-07 12:00:00"},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert reg.mode == "away"
    from homeassistant.util import dt as dt_util

    shown = dt_util.parse_datetime(hass.states.get("datetime.rika_regulator_away_return").state)
    assert shown == _local("2026-12-07T12:00:00")

    freezer.move_to(_local("2026-12-07T12:00:00"))
    await reg.async_evaluate()
    await hass.async_block_till_done()
    assert reg.mode == "auto" and reg.away_until is None and not reg.firenet
    assert hass.states.get("select.rika_regulator_mode").state == "auto"
    assert hass.states.get("datetime.rika_regulator_away_return").state == "unknown"
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_away_return_in_comfort_period_starts_early(hass: HomeAssistant, freezer) -> None:
    """Return at 19:00 (comfort 17:30-22:30) with the anticipated start on:
    room 16 °C, default learning -> Away ends up to 3 h before the return."""
    freezer.move_to(_local("2026-12-07T15:00:00"))
    set_stove(hass, room=16.0)
    entry = await setup_entry(hass, mode="away")
    reg = entry.runtime_data
    reg.preheat_enabled = True
    await reg.async_set_away_return(_local("2026-12-07T19:00:00"))
    assert reg.mode == "away"

    freezer.move_to(_local("2026-12-07T16:01:00"))  # 19:00 - 3 h (max lead) passed
    await reg.async_evaluate()
    assert reg.mode == "auto"
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_leaving_away_clears_return_date(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(_local("2026-12-07T10:00:00"))
    set_stove(hass)
    entry = await setup_entry(hass, mode="away")
    reg = entry.runtime_data
    await reg.async_set_away_return(_local("2026-12-20T18:00:00"))
    await reg.async_set_mode("comfort")
    assert reg.away_until is None
    # A stale date from a previous trip does not end a new Away mode at once.
    reg.away_until = time.time() - 3600
    await reg.async_set_mode("away")
    assert reg.away_until is None and reg.mode == "away"
    assert await hass.config_entries.async_unload(entry.entry_id)
