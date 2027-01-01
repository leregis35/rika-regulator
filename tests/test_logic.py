"""Tests of the pure regulation logic (no Home Assistant needed)."""

from __future__ import annotations

import pathlib
import sys

import pytest

sys.path.insert(
    0, str(pathlib.Path(__file__).parents[1] / "custom_components" / "rika_regulator")
)

import logic  # noqa: E402
from logic import (  # noqa: E402
    CMD_HVAC,
    CMD_POWER,
    CMD_PRESET,
    DEFAULT_LAG_MIN,
    DEFAULT_RATE,
    DEFAULT_SCHEDULE,
    Inputs,
    Memory,
    RiseSample,
    Setpoints,
    Settings,
    StopSample,
    active_setpoint,
    analyze_rise,
    compute_power,
    decide,
    estimate_rate,
    estimate_stop_rise,
    parse_day,
    parse_schedule,
    preheat_duration_min,
    real_mode,
    schedule_state,
    stop_offset,
    temperature_rate,
)

S = Settings(power_max=80, power_min=50, anticipation_min=30, band=1.0)
NOW = 1_000_000.0
OLD = NOW - 10_000


def inputs(**kw) -> Inputs:
    base = dict(
        now=NOW,
        room_temp=21.0,
        setpoint=21.0,
        rate=0.0,
        status="running",
        hvac="heat",
        preset="none",
        power=60,
        boost=False,
    )
    base.update(kw)
    return Inputs(**base)


def memory(**kw) -> Memory:
    base = dict(
        expected_mode="heat",
        expected_power=60,
        last_command=OLD,
        last_power_command=OLD,
        last_start=OLD,
        last_stop=OLD,
        running_since=OLD,
    )
    base.update(kw)
    return Memory(**base)


# --- compute_power -------------------------------------------------------------


def test_power_table_matches_v43_package():
    # (temp, rate) -> expected, values validated with the YAML V4.3 package
    expected = {
        (18.0, 0): 100,
        (19.0, 1.5): 90,
        (19.5, 1.0): 80,
        (20.0, 0): 80,
        (20.5, 1.0): 65,
        (20.8, 0): 70,
        (21.0, 0): 65,
        (21.0, 1.0): 50,
        (21.3, 0): 55,
    }
    for (temp, rate), power in expected.items():
        assert compute_power(temp, 21.0, rate, S) == power, (temp, rate)


def test_power_boost_is_100():
    assert compute_power(21.4, 21.0, 2.0, S, boost=True) == 100


def test_power_min_never_above_max():
    settings = Settings(power_max=50, power_min=70)
    assert compute_power(21.4, 21.0, 0, settings) == 50


def test_power_rate_is_clamped():
    assert compute_power(20.0, 21.0, 50, S) == compute_power(20.0, 21.0, 3, S)


# --- real_mode -------------------------------------------------------------------


def test_real_mode():
    assert real_mode("off", "comfort") == "off_comfort"
    assert real_mode("off", "none") == "off"
    assert real_mode("heat", "comfort") == "comfort"
    assert real_mode("heat", "none") == "heat"
    assert real_mode("auto", None) == "auto"
    assert real_mode("unavailable", None) is None


# --- decide ------------------------------------------------------------------------


def test_initial_sync():
    d = decide(inputs(), Memory(), S)
    assert d.commands == []
    assert d.memory.expected_mode == "heat"
    assert d.memory.expected_power == 60


def test_missing_data_does_nothing():
    d = decide(inputs(room_temp=None), memory(), S)
    assert d.reason == "missing_data" and d.commands == []


def test_external_change_detected_after_grace():
    d = decide(inputs(power=90), memory(), S)
    assert d.firenet_detected


def test_external_change_waits_cloud_grace():
    d = decide(inputs(power=90), memory(last_command=NOW - 60), S)
    assert not d.firenet_detected and d.reason == "waiting_cloud"


def test_comfort_chosen_in_firenet_while_off_is_detected():
    d = decide(
        inputs(hvac="off", preset="comfort", status="stove_off"),
        memory(expected_mode="off"),
        S,
    )
    assert d.firenet_detected


def test_stop_at_high_threshold():
    d = decide(inputs(room_temp=21.5), memory(), S)
    assert d.commands == [(CMD_HVAC, "off")]
    assert d.memory.expected_mode == "off"
    assert d.memory.last_stop == NOW


def test_stop_waits_min_run_unless_large_overshoot():
    recent = memory(last_start=NOW - 600)
    # no stop yet: the stove goes to minimum power instead
    assert decide(inputs(room_temp=21.6), recent, S).commands == [(CMD_POWER, 50)]
    assert decide(inputs(room_temp=22.0), recent, S).commands == [(CMD_HVAC, "off")]


def test_stop_keeps_comfort_preset_as_expected():
    d = decide(
        inputs(room_temp=21.6, hvac="heat", preset="comfort"),
        memory(expected_mode="comfort"),
        S,
    )
    assert d.memory.expected_mode == "off_comfort"


def test_start_at_low_threshold_with_100():
    d = decide(
        inputs(room_temp=20.5, hvac="off", status="stove_off", power=50),
        memory(expected_mode="off", expected_power=50),
        S,
    )
    assert d.commands == [(CMD_POWER, 100), (CMD_HVAC, "heat"), (CMD_PRESET, "none")]
    assert d.memory.expected_power == 100 and d.memory.last_start == NOW


def test_no_start_before_min_off():
    d = decide(
        inputs(room_temp=20.0, hvac="off", status="stove_off", power=50),
        memory(expected_mode="off", expected_power=50, last_stop=NOW - 300),
        S,
    )
    assert d.commands == []


def test_no_start_during_burn_off():
    d = decide(
        inputs(room_temp=20.0, hvac="off", status="burn_off", power=50),
        memory(expected_mode="off", expected_power=50),
        S,
    )
    assert d.commands == []


def test_boost_starts_below_high_threshold():
    d = decide(
        inputs(room_temp=21.2, hvac="off", status="stove_off", power=50, boost=True),
        memory(expected_mode="off", expected_power=50),
        S,
    )
    assert (CMD_HVAC, "heat") in d.commands


def test_comfort_not_burning_is_switched_off():
    d = decide(
        inputs(hvac="heat", preset="comfort", status="standby"),
        memory(expected_mode="comfort"),
        S,
    )
    assert d.commands == [(CMD_HVAC, "off")]


def test_comfort_burning_goes_manual():
    for status in ("running", "clean", "ignition_on", "starting_up"):
        d = decide(
            inputs(room_temp=20.8, hvac="heat", preset="comfort", status=status),
            memory(expected_mode="comfort"),
            S,
        )
        assert d.commands == [(CMD_HVAC, "heat"), (CMD_PRESET, "none")], status


def test_modulation():
    d = decide(inputs(room_temp=20.8, power=60), memory(), S)
    assert d.commands == [(CMD_POWER, 70)]
    assert d.memory.expected_power == 70


def test_no_modulation_during_startup_boost():
    d = decide(inputs(room_temp=20.8), memory(running_since=NOW - 120), S)
    assert d.commands == []


def test_no_modulation_too_often_unless_boost():
    m = memory(last_power_command=NOW - 120)
    assert decide(inputs(room_temp=20.8), m, S).commands == []
    assert decide(inputs(room_temp=20.8, boost=True), m, S).commands == [(CMD_POWER, 100)]


def test_no_modulation_while_cleaning():
    d = decide(inputs(room_temp=20.8, status="clean"), memory(), S)
    assert d.commands == []


# --- setpoint & rate -------------------------------------------------------------------


def test_active_setpoint():
    sp = Setpoints(comfort=21, eco=18, remote_work=20.5, away=16)
    assert active_setpoint("auto", True, sp) == (21, "comfort")
    assert active_setpoint("auto", False, sp) == (18, "eco")
    assert active_setpoint("auto", None, sp) == (21, "comfort")
    assert active_setpoint("remote_work", False, sp) == (20.5, "remote_work")
    assert active_setpoint("away", True, sp) == (16, "away")


def test_temperature_rate():
    samples = [(t * 60.0, 20.0 + t * 0.01) for t in range(11)]  # +0.6 °C/h
    assert temperature_rate(samples) == 0.6
    assert temperature_rate(samples[:3]) == 0.0  # span too short
    assert temperature_rate([]) == 0.0


def test_module_has_no_homeassistant_import():
    source = pathlib.Path(logic.__file__).read_text(encoding="utf-8")
    assert "import homeassistant" not in source and "from homeassistant" not in source


# --- tunable startup & relaunch ------------------------------------------------------


def test_startup_power_and_duration_are_settings():
    settings = Settings(startup_power=80, startup_min=10)
    d = decide(
        inputs(room_temp=20.5, hvac="off", status="stove_off", power=50),
        memory(expected_mode="off", expected_power=50),
        settings,
    )
    assert d.commands[0] == (CMD_POWER, 80)
    # still within the 10 min startup phase after 6 min: no modulation
    m = memory(running_since=NOW - 360)
    assert decide(inputs(room_temp=20.8), m, settings).commands == []


def test_boost_start_is_always_100():
    settings = Settings(startup_power=70)
    d = decide(
        inputs(room_temp=21.2, hvac="off", status="stove_off", power=50, boost=True),
        memory(expected_mode="off", expected_power=50),
        settings,
    )
    assert d.commands[0] == (CMD_POWER, 100)


def test_relaunch_settings():
    settings = Settings(power_max=80, power_min=50, relaunch_gap=2.0, relaunch_power=90)
    assert compute_power(18.0, 21.0, 0, settings) == 90  # gap 3 >= 2
    assert compute_power(19.25, 21.0, 0, settings) == 85  # ramp 1.5 -> 2.0
    assert compute_power(19.5, 21.0, 0, settings) == 80  # gap 1.5: ramp start


def test_relaunch_disabled_with_power_max():
    settings = Settings(power_max=80, power_min=50, relaunch_power=80)
    assert compute_power(17.0, 21.0, 0, settings) == 80


# --- built-in schedule --------------------------------------------------------------------



def test_parse_day():
    assert parse_day("06:00-08:30, 17:30-22:30") == [(360, 510), (1050, 1350)]
    assert parse_day("17:30-22:30; 6:00-8:30") == [(360, 510), (1050, 1350)]
    assert parse_day("") == []
    assert parse_day("20:00-24:00") == [(1200, 1440)]
    for bad in ("08:00", "09:00-08:00", "25:00-26:00", "06:00-08:00, 07:00-09:00", "abc"):
        with pytest.raises(ValueError):
            parse_day(bad)


def test_parse_schedule_reports_day():
    with pytest.raises(ValueError, match="wed"):
        parse_schedule({**DEFAULT_SCHEDULE, "wed": "nope"})


def test_schedule_state():
    week = parse_schedule(DEFAULT_SCHEDULE)
    # Monday 07:00 -> comfort, change at 08:30
    assert schedule_state(week, 0, 420) == (True, 90)
    # Monday 09:00 -> eco, comfort at 17:30
    assert schedule_state(week, 0, 540) == (False, 510)
    # Friday 23:00 -> eco, Saturday comfort at 07:30
    assert schedule_state(week, 4, 1380) == (False, 60 + 450)
    # Sunday 23:30 -> eco, Monday 06:00
    assert schedule_state(week, 6, 1410) == (False, 30 + 360)


def test_schedule_until_midnight_and_empty_week():
    week = parse_schedule({**DEFAULT_SCHEDULE, "mon": "20:00-24:00", "tue": "00:00-06:00"})
    assert schedule_state(week, 0, 1300) == (True, 140 + 360)  # Monday 21:40 -> Tue 06:00
    empty = parse_schedule({d: "" for d in DEFAULT_SCHEDULE})
    assert schedule_state(empty, 2, 600) == (False, -1)


# --- learning & preheat --------------------------------------------------------------------



def _rise(lag_min=15, rate=1.2, minutes=200, start=18.0):
    """Points every minute: flat during lag, then +rate °C/h."""
    pts = []
    for m in range(minutes + 1):
        temp = start if m < lag_min else start + 0.1 + (m - lag_min) * rate / 60
        pts.append((m * 60.0, round(temp, 2)))
    return pts


def test_analyze_rise():
    rate, lag = analyze_rise(_rise(), 0.0, 18.0, 20.8)
    assert abs(rate - 1.2) < 0.05
    assert lag == 20  # +0.1 at 15 min, +0.2 five minutes later


def test_analyze_rise_needs_target_and_gap():
    assert analyze_rise(_rise(minutes=60), 0.0, 18.0, 20.8) is None  # not reached
    assert analyze_rise(_rise(start=20.4), 0.0, 20.4, 20.8) is None  # gap too small
    flat = [(m * 60.0, 18.0) for m in range(200)]
    assert analyze_rise(flat, 0.0, 18.0, 20.8) is None


def test_analyze_rise_matches_real_tuesday():
    # Tue 8 Dec: ignition 05:21 at 17.6 °C, a 0.1 °C jitter at once, real
    # gain (+0.2) after 46 min, 20.8 °C after 198 min -> 3.0 °C / 152 min
    pts = [(0.0, 17.6), (60.0, 17.7), (120.0, 17.6), (46 * 60.0, 17.8), (198 * 60.0, 20.8)]
    rate, lag = analyze_rise(pts, 0.0, 17.6, 20.8)
    assert rate == 1.18 and lag == 46


def test_estimate_rate_defaults_and_median():
    assert estimate_rate([], 5.0) == (DEFAULT_RATE, DEFAULT_LAG_MIN)
    s = [RiseSample(0, r, 15, None, 18) for r in (1.0, 1.2, 1.4)]
    assert estimate_rate(s, 5.0) == (1.2, 15)


def test_estimate_rate_follows_outdoor_temperature():
    # colder outside -> slower rise
    s = [RiseSample(0, 0.6 + 0.1 * ext, 20, ext, 18) for ext in (0, 3, 6, 9)]
    cold, _ = estimate_rate(s, 0.0)
    mild, _ = estimate_rate(s, 9.0)
    assert cold < mild
    assert abs(cold - 0.6) < 0.05 and abs(mild - 1.5) < 0.05


def test_estimate_rate_ignores_unphysical_trend():
    # faster when colder makes no sense: median is used
    s = [RiseSample(0, r, 30, ext, 18) for r, ext in ((1.4, 1), (1.3, 4), (1.1, 8), (0.9, 10))]
    assert estimate_rate(s, 0.0)[0] == estimate_rate(s, 10.0)[0] == 1.2


def test_stop_rise_learning():
    assert estimate_stop_rise([], 5.0) == 0.0
    # real week: small rise when cold, bigger when mild
    pairs = [(1.6, 0.1), (5.1, 0.1), (8.1, 0.1), (10.2, 0.3), (10.8, 0.4), (10.9, 0.8), (10.8, 1.1)]
    s = [StopSample(0, r, ext) for ext, r in pairs]
    assert estimate_stop_rise(s, 2.0) < estimate_stop_rise(s, 10.5)
    assert stop_offset(estimate_stop_rise(s, 10.5), 0.5) == 0.4  # capped: stop >= setpoint + 0.1
    assert stop_offset(0.15, 0.5) == 0.15


def test_decide_stops_earlier_with_learned_offset():
    assert decide(inputs(room_temp=21.2), memory(), S).commands != [(CMD_HVAC, "off")]
    d = decide(inputs(room_temp=21.2, stop_offset=0.3), memory(), S)
    assert d.commands == [(CMD_HVAC, "off")]


def test_preheat_duration():
    # 18 -> 20.8 at 1.2 °C/h + 20 min lag = 20 + 140 = 160 min
    assert preheat_duration_min(18.0, 20.8, 1.2, 20, 3) == 160
    assert preheat_duration_min(18.0, 20.8, 0.5, 20, 3) == 180  # capped
    assert preheat_duration_min(21.0, 20.8, 1.2, 20, 3) == 0


# --- lost commands ------------------------------------------------------------------


def test_lost_stop_command_is_sent_again_not_firenet():
    # Night of 12-13 Dec: the "off" sent at the high threshold was not applied,
    # the stove kept burning and HA took it for a FireNet change for 3 h.
    hot = inputs(room_temp=22.1, now=NOW)
    first = decide(hot, memory(), S)
    assert first.reason == "stop_high_threshold"
    assert first.commands == [(CMD_HVAC, "off")]
    assert first.memory.before_mode == "heat"

    later = inputs(room_temp=22.3, now=NOW + 200)  # still heat + none, 60 %
    retry = decide(later, first.memory, S)
    assert not retry.firenet_detected
    assert retry.reason == "retry_command"
    assert retry.commands == [(CMD_HVAC, "off")]
    assert retry.memory.retries == 1

    again = decide(inputs(room_temp=22.4, now=NOW + 400), retry.memory, S)
    assert again.reason == "retry_command" and again.memory.retries == 2

    applied = decide(inputs(room_temp=22.4, hvac="off", now=NOW + 600), again.memory, S)
    assert applied.reason != "retry_command" and not applied.firenet_detected


def test_lost_power_command_is_sent_again():
    d = decide(inputs(room_temp=21.3, power=80, now=NOW), memory(expected_power=80), S)
    assert d.reason == "modulation"
    target = d.commands[0][1]
    retry = decide(inputs(room_temp=21.3, power=80, now=NOW + 200), d.memory, S)
    assert retry.reason == "retry_command"
    assert retry.commands == [(CMD_POWER, target)]


def test_real_firenet_change_after_command_is_still_detected():
    first = decide(inputs(room_temp=22.1, now=NOW), memory(), S)
    # Someone selects Comfort in the app instead.
    d = decide(inputs(room_temp=22.1, preset="comfort", now=NOW + 200), first.memory, S)
    assert d.firenet_detected


def test_memory_survives_json_round_trip():
    import json
    from dataclasses import asdict

    first = decide(inputs(room_temp=22.1, now=NOW), memory(), S)
    stored = Memory(**json.loads(json.dumps(asdict(first.memory))))
    retry = decide(inputs(room_temp=22.3, now=NOW + 200), stored, S)
    assert retry.reason == "retry_command"
    assert retry.commands == [(CMD_HVAC, "off")]


# --- schedule helper with a "mode" per block --------------------------------------


def test_block_is_comfort():
    from logic import block_is_comfort

    assert block_is_comfort(None)
    assert block_is_comfort({})
    assert block_is_comfort({"mode": "confort"})
    assert block_is_comfort({"mode": "Confort"})
    assert block_is_comfort({"mode": "comfort"})
    assert not block_is_comfort({"mode": "nuit_absence"})
    assert not block_is_comfort({"mode": "éco"})


def test_week_from_ha_schedule_keeps_only_comfort_blocks():
    from datetime import time

    from logic import week_from_ha_schedule

    night = {"mode": "nuit_absence"}
    comfort = {"mode": "confort"}
    weekday = [
        {"from": time(0, 0), "to": time(5, 20), "data": night},
        {"from": time(5, 20), "to": time(13, 30), "data": comfort},
        {"from": time(13, 30), "to": time(17, 0), "data": night},
        {"from": time(17, 0), "to": time(22, 30), "data": comfort},
        {"from": time(22, 30), "to": time.max, "data": night},
    ]
    config = {d: weekday for d in ("monday", "tuesday", "wednesday", "thursday", "friday")}
    config["saturday"] = [
        {"from": "00:00:00", "to": "06:00:00", "data": night},
        {"from": "06:00:00", "to": "23:00:00", "data": comfort},
        {"from": "23:00:00", "to": "24:00:00", "data": night},
    ]
    config["sunday"] = [
        {"from": time(0, 0), "to": time(7, 0), "data": night},
        {"from": time(7, 0), "to": time(22, 30), "data": comfort},
        {"from": time(22, 30), "to": time(23, 59, 59), "data": night},
    ]
    week = week_from_ha_schedule(config)
    assert week["mon"] == [(320, 810), (1020, 1350)]
    assert week["sat"] == [(360, 1380)]
    assert week["sun"] == [(420, 1350)]
    # Saturday 23:30: eco, next comfort at Sunday 07:00 (7.5 h later).
    assert schedule_state(week, 5, 23 * 60 + 30) == (False, 450)
    # Sunday 07:40: comfort until 22:30.
    assert schedule_state(week, 6, 7 * 60 + 40) == (True, 890)


def test_week_from_ha_schedule_rejects_garbage():
    from logic import week_from_ha_schedule

    with pytest.raises(ValueError):
        week_from_ha_schedule({"monday": [{"from": "x"}]})


def test_power_band_follows_learned_early_stop():
    """Early stop at 21.1 °C (high 21.5 - learned 0.4): the power is back at
    its minimum at 21.0 °C instead of 21.5 °C, so it is not still at 60 % when
    the stove stops."""
    expected = {19.5: 100, 20.0: 80, 20.5: 65, 20.8: 55, 21.0: 50, 21.1: 50}
    for temp, power in expected.items():
        assert compute_power(temp, 21.0, 0, S, stop_offset=0.4) == power, temp
    # Without learned early stop nothing changes.
    assert compute_power(21.0, 21.0, 0, S, stop_offset=0.0) == 65
    # Small offset: stop at 21.4, minimum power at 21.3.
    assert compute_power(21.3, 21.0, 0, S, stop_offset=0.1) == 50
    assert compute_power(21.0, 21.0, 0, S, stop_offset=0.1) == 60


def test_modulation_uses_the_stop_offset():
    d = decide(inputs(room_temp=21.0, power=65, stop_offset=0.4, now=NOW), memory(expected_power=65), S)
    assert d.reason == "modulation"
    assert d.commands == [(CMD_POWER, 50)]
