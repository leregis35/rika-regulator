"""Home Assistant glue of RIKA Regulator: inputs, persistence, commands."""

from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from dataclasses import asdict, fields, replace
from datetime import datetime, timedelta
from typing import Any

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_ENTITY_ID,
    CONF_NAME,
    EVENT_CALL_SERVICE,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import CALLBACK_TYPE, Context, Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_time_change,
    async_track_time_interval,
)
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from . import logic
from .const import (
    AWAY_FIRENET_MAX_H,
    COMMAND_DELAY_S,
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
    DEFAULT_FIRENET_MAX_H,
    DEFAULT_NAME,
    DEFAULT_NOTIFICATIONS,
    DEFAULT_PREHEAT_MAX_LEAD_H,
    DEFAULT_REMOTE_WORK_END,
    DOMAIN,
    EVENT_FIRENET_PRIORITY,
    RISE_MAX_S,
    SIGNAL_UPDATE,
    STATE_CLEANING,
    STATE_DISABLED,
    STATE_STOPPED,
    STATE_FIRENET,
    STATE_HEATING,
    STATE_IGNITION,
    STATE_SHUTDOWN,
    STATE_STOVE_OTHER,
    STATE_STOVE_UNAVAILABLE,
    STATE_WAITING,
    STORAGE_VERSION,
    TICK_SECONDS,
    USER_COMMAND_RESYNC_S,
)

_LOGGER = logging.getLogger(__name__)

INVALID_STATES = (None, STATE_UNKNOWN, STATE_UNAVAILABLE, "")

# Numbers exposed as entities: key -> (container, field)
NUMBER_FIELDS: dict[str, tuple[str, str]] = {
    "setpoint_comfort": ("setpoints", "comfort"),
    "setpoint_eco": ("setpoints", "eco"),
    "setpoint_remote_work": ("setpoints", "remote_work"),
    "setpoint_away": ("setpoints", "away"),
    "power_max": ("settings", "power_max"),
    "power_min": ("settings", "power_min"),
    "anticipation": ("settings", "anticipation_min"),
    "band": ("settings", "band"),
    "hysteresis": ("settings", "hysteresis"),
    "min_run": ("settings", "min_run_min"),
    "min_off": ("settings", "min_off_min"),
    "startup_power": ("settings", "startup_power"),
    "startup_duration": ("settings", "startup_min"),
    "relaunch_gap": ("settings", "relaunch_gap"),
    "relaunch_power": ("settings", "relaunch_power"),
    "firenet_max_duration": ("self", "firenet_max_h"),
    "preheat_max_lead": ("self", "preheat_max_lead_h"),
}
# Changing these is a user choice that takes control back from FireNet.
RELEASE_ON_CHANGE = {
    "setpoint_comfort",
    "setpoint_eco",
    "setpoint_remote_work",
    "setpoint_away",
}


def _float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


class RikaRegulator:
    """Runs the regulation for one stove."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        conf = {**entry.data, **entry.options}
        self.name: str = conf.get(CONF_NAME, DEFAULT_NAME)
        self.climate_id: str = conf[CONF_CLIMATE]
        self.power_id: str = conf[CONF_POWER]
        self.status_id: str = conf[CONF_STATUS]
        self.room_id: str = conf[CONF_ROOM_TEMP]
        self.outdoor_id: str | None = conf.get(CONF_OUTDOOR_TEMP) or None
        self.schedule_id: str | None = conf.get(CONF_SCHEDULE) or None
        self._ha_week: dict[str, list[tuple[int, int]]] | None = None
        self.remote_work_end = dt_util.parse_time(
            conf.get(CONF_REMOTE_WORK_END) or DEFAULT_REMOTE_WORK_END
        )
        self.boost_duration_min = float(
            conf.get(CONF_BOOST_DURATION, DEFAULT_BOOST_DURATION)
        )
        self.notifications: bool = conf.get(CONF_NOTIFICATIONS, DEFAULT_NOTIFICATIONS)
        days = {
            day: conf.get(CONF_SCHEDULE_DAY.format(day), logic.DEFAULT_SCHEDULE[day])
            for day in logic.DAYS
        }
        try:
            self.week = logic.parse_schedule(days)
        except ValueError as err:
            _LOGGER.warning("Invalid schedule for %s, using the default schedule", err)
            self.week = logic.parse_schedule(logic.DEFAULT_SCHEDULE)
        self.schedule_text = days

        # Persisted state
        self.pilot = False
        self.enabled = True  # main on/off switch: off = stove off, no schedule
        self.firenet = False
        self.firenet_since = 0.0
        self.boost_until = 0.0
        self.mode = logic.MODE_SELECT_AUTO
        self.setpoints = logic.Setpoints()
        self.settings = logic.Settings()
        self.firenet_max_h = DEFAULT_FIRENET_MAX_H
        self.memory = logic.Memory()
        self.preheat_enabled = False
        self.preheat_max_lead_h = DEFAULT_PREHEAT_MAX_LEAD_H
        self.rise_samples: list[logic.RiseSample] = []
        self.stop_samples: list[logic.StopSample] = []
        self.learned_stop_enabled = True

        # Runtime values (exposed by sensors)
        self.setpoint: float | None = None
        self.effective_mode: str | None = None
        self.rate = 0.0
        self.predicted: float | None = None
        self.calculated_power: int | None = None
        self.last_reason = ""
        self.comfort_period: bool | None = None
        self.next_change: datetime | None = None
        self.learned_rate = logic.DEFAULT_RATE
        self.learned_lag = logic.DEFAULT_LAG_MIN
        self.preheat_start: datetime | None = None
        self.preheat_minutes: float | None = None
        self.preheating = False
        self._preheat_until = 0.0
        self._rise: dict[str, Any] | None = None
        self._stop: dict[str, Any] | None = None
        self.learned_stop_rise = 0.0
        self.applied_stop_offset = 0.0

        self._samples: deque[tuple[float, float]] = deque(maxlen=240)
        self._store: Store = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}")
        self._lock = asyncio.Lock()
        self._unsubs: list[CALLBACK_TYPE] = []
        self._resync_unsub: CALLBACK_TYPE | None = None
        self._context = Context()
        self._notification_id = f"{DOMAIN}_{entry.entry_id}_firenet"

    # ------------------------------------------------------------------ setup

    async def async_load(self) -> None:
        """Restore the persisted state."""
        data = await self._store.async_load() or {}
        self.pilot = bool(data.get("pilot", False))
        self.enabled = bool(data.get("enabled", True))
        self.firenet = bool(data.get("firenet", False))
        self.firenet_since = float(data.get("firenet_since", 0.0))
        self.boost_until = float(data.get("boost_until", 0.0))
        if data.get("mode") in logic.MODE_SELECT_OPTIONS:
            self.mode = data["mode"]
        self.firenet_max_h = float(data.get("firenet_max_h", DEFAULT_FIRENET_MAX_H))
        self.setpoints = _restore(logic.Setpoints, data.get("setpoints"))
        self.settings = _restore(logic.Settings, data.get("settings"))
        self.memory = _restore(logic.Memory, data.get("memory"))
        self.preheat_enabled = bool(data.get("preheat_enabled", False))
        away_until = data.get("away_until")
        self.away_until: float | None = (
            float(away_until) if isinstance(away_until, (int, float)) else None
        )
        self.preheat_max_lead_h = float(
            data.get("preheat_max_lead_h", DEFAULT_PREHEAT_MAX_LEAD_H)
        )
        # Rises measured with an older method are dropped (v0.3.0 underestimated).
        self.rise_samples = [
            _restore(logic.RiseSample, item)
            for item in data.get("rise_samples", [])
            if isinstance(item, dict) and item.get("method") == logic.LEARNING_METHOD
        ][-logic.MAX_SAMPLES :]
        self.stop_samples = [
            _restore(logic.StopSample, item)
            for item in data.get("stop_samples", [])
            if isinstance(item, dict) and "rise" in item
        ][-logic.MAX_SAMPLES :]
        self.learned_stop_enabled = bool(data.get("learned_stop_enabled", True))

    @callback
    def async_start(self) -> None:
        """Start listening and regulating."""
        watched = [self.climate_id, self.power_id, self.status_id, self.room_id]
        if self.schedule_id:
            watched.append(self.schedule_id)
        if self.outdoor_id:
            watched.append(self.outdoor_id)
        self._unsubs.append(
            async_track_state_change_event(self.hass, watched, self._on_state_change)
        )
        self._unsubs.append(
            async_track_time_interval(
                self.hass, self._on_tick, timedelta(seconds=TICK_SECONDS)
            )
        )
        if self.remote_work_end is not None:
            self._unsubs.append(
                async_track_time_change(
                    self.hass,
                    self._on_remote_work_end,
                    hour=self.remote_work_end.hour,
                    minute=self.remote_work_end.minute,
                    second=self.remote_work_end.second,
                )
            )
        self._unsubs.append(
            self.hass.bus.async_listen(EVENT_CALL_SERVICE, self._on_call_service)
        )
        self._add_sample()
        self.hass.async_create_task(self._first_evaluate())

    async def _first_evaluate(self) -> None:
        await self._refresh_ha_schedule()
        await self.async_evaluate()

    async def async_unload(self) -> None:
        """Stop everything and save."""
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        if self._resync_unsub:
            self._resync_unsub()
            self._resync_unsub = None
        await self._store.async_save(self._as_dict())

    # ------------------------------------------------------------ persistence

    def _as_dict(self) -> dict[str, Any]:
        return {
            "pilot": self.pilot,
            "enabled": self.enabled,
            "firenet": self.firenet,
            "firenet_since": self.firenet_since,
            "boost_until": self.boost_until,
            "mode": self.mode,
            "firenet_max_h": self.firenet_max_h,
            "setpoints": asdict(self.setpoints),
            "settings": asdict(self.settings),
            "memory": asdict(self.memory),
            "preheat_enabled": self.preheat_enabled,
            "away_until": self.away_until,
            "preheat_max_lead_h": self.preheat_max_lead_h,
            "rise_samples": [asdict(sample) for sample in self.rise_samples],
            "stop_samples": [asdict(sample) for sample in self.stop_samples],
            "learned_stop_enabled": self.learned_stop_enabled,
        }

    @callback
    def _save(self) -> None:
        self._store.async_delay_save(self._as_dict, 5)

    @callback
    def _push(self) -> None:
        async_dispatcher_send(self.hass, SIGNAL_UPDATE.format(self.entry.entry_id))

    # -------------------------------------------------------------- reading

    def _state(self, entity_id: str | None) -> str | None:
        if not entity_id:
            return None
        state = self.hass.states.get(entity_id)
        return None if state is None or state.state in INVALID_STATES else state.state

    def _attr(self, entity_id: str, attribute: str) -> Any:
        state = self.hass.states.get(entity_id)
        return None if state is None else state.attributes.get(attribute)

    @property
    def room_temp(self) -> float | None:
        return _float(self._state(self.room_id))

    @property
    def outdoor_temp(self) -> float | None:
        return _float(self._state(self.outdoor_id))

    @property
    def status(self) -> str | None:
        return self._state(self.status_id)

    @property
    def boost(self) -> bool:
        return self.boost_until > time.time()

    def _update_schedule(self) -> None:
        """Comfort period from the external schedule entity if set,
        otherwise from the built-in weekly schedule."""
        if self.schedule_id:
            state = self._state(self.schedule_id)
            if state is not None and self._ha_week is not None:
                # Full schedule known: blocks with a non-comfort "mode" are eco,
                # and the next change is the next comfort/eco boundary.
                self._schedule_from_week(self._ha_week)
                return
            self.comfort_period = (
                None
                if state is None
                else state == "on"
                and logic.block_is_comfort(
                    {"mode": self._attr(self.schedule_id, "mode")}
                )
            )
            next_event = self._attr(self.schedule_id, "next_event")
            if isinstance(next_event, str):
                next_event = dt_util.parse_datetime(next_event)
            self.next_change = next_event if isinstance(next_event, datetime) else None
            return
        self._schedule_from_week(self.week)

    @property
    def schedule_source(self) -> str:
        """Where the comfort periods come from (shown on the binary sensor)."""
        if not self.schedule_id:
            return "built_in"
        return "entity_blocks" if self._ha_week is not None else "entity"

    def _schedule_from_week(self, week: dict[str, list[tuple[int, int]]]) -> None:
        now = dt_util.now()
        minute = now.hour * 60 + now.minute
        on, delta = logic.schedule_state(week, now.weekday(), minute)
        self.comfort_period = on
        self.next_change = (
            None
            if delta < 0
            else now.replace(second=0, microsecond=0) + timedelta(minutes=delta)
        )

    def _inputs(self, now: float) -> logic.Inputs:
        return logic.Inputs(
            now=now,
            room_temp=self.room_temp,
            setpoint=self.setpoint,
            rate=self.rate,
            status=self.status,
            hvac=self._state(self.climate_id),
            preset=self._attr(self.climate_id, "preset_mode"),
            power=_float(self._state(self.power_id)),
            boost=self.boost,
        )

    def _add_sample(self) -> None:
        temp = self.room_temp
        if temp is not None:
            self._samples.append((time.time(), temp))

    # -------------------------------------------------------------- events

    @callback
    def _on_state_change(self, event: Event) -> None:
        entity_id = event.data["entity_id"]
        old = event.data.get("old_state")
        new = event.data.get("new_state")
        old_s = None if old is None else old.state
        new_s = None if new is None else new.state
        if entity_id == self.room_id:
            self._add_sample()
        elif entity_id == self.status_id:
            if old_s in logic.IGNITION_STATES and new_s in logic.RUNNING_STATES:
                self.memory = replace(self.memory, running_since=time.time())
            if new_s in logic.IGNITION_STATES and old_s not in logic.BURNING_STATES:
                self._start_rise()
            if new_s in logic.SHUTDOWN_STATES and old_s in logic.BURNING_STATES:
                self._start_stop()
        elif entity_id == self.schedule_id:
            self.hass.async_create_task(self._first_evaluate())
            return
        self.hass.async_create_task(self.async_evaluate())

    async def _refresh_ha_schedule(self) -> None:
        """Read the whole schedule helper (blocks and their "mode" data)."""
        if not self.schedule_id or self._state(self.schedule_id) is None:
            self._ha_week = None
            return
        try:
            response = await self.hass.services.async_call(
                "schedule",
                "get_schedule",
                {ATTR_ENTITY_ID: self.schedule_id},
                blocking=True,
                return_response=True,
            )
            config = (response or {}).get(self.schedule_id)
            self._ha_week = logic.week_from_ha_schedule(config or {})
        except (HomeAssistantError, ValueError, KeyError, AttributeError) as err:
            if self._ha_week is not None:
                _LOGGER.debug("Could not read %s: %s", self.schedule_id, err)
            self._ha_week = None

    async def _on_tick(self, _now: Any) -> None:
        await self._refresh_ha_schedule()
        self._add_sample()
        self._track_rise()
        self._track_stop()
        await self.async_evaluate()

    # ------------------------------------------------------------ learning

    def _start_rise(self) -> None:
        """A start was seen (whoever asked for it): observe the rise."""
        temp = self.room_temp
        if temp is None:
            self._rise = None
            return
        self._rise = {
            "t0": time.time(),
            "start_temp": temp,
            "outdoor": self.outdoor_temp,
            "points": [],
            "comfort_preset": False,
        }

    def _track_rise(self) -> None:
        """Record one point of the current rise; analyse it once the room
        reaches the setpoint (minus the preheat margin) or the stove stops."""
        rise = self._rise
        if rise is None:
            return
        now = time.time()
        status = self.status
        temp = self.room_temp
        if (self._attr(self.climate_id, "preset_mode") or "").lower() == "comfort":
            # The stove's own Comfort thermostat chooses the power: not comparable.
            rise["comfort_preset"] = True
        if temp is not None:
            rise["points"].append((now, temp))
        target = (
            None if self.setpoint is None else self.setpoint - logic.PREHEAT_TARGET_MARGIN
        )
        reached = target is not None and temp is not None and temp >= target - 1e-6
        ended = status not in logic.BURNING_STATES or now - rise["t0"] > RISE_MAX_S
        if not (reached or ended):
            return
        self._rise = None
        if rise["comfort_preset"] or target is None:
            _LOGGER.debug("Rise ignored (stove Comfort mode or no setpoint)")
            return
        result = logic.analyze_rise(rise["points"], rise["t0"], rise["start_temp"], target)
        if result is None:
            _LOGGER.debug("Rise not usable (%s points)", len(rise["points"]))
            return
        rate, lag = result
        self.rise_samples = (
            self.rise_samples
            + [
                logic.RiseSample(
                    timestamp=rise["t0"],
                    rate=rate,
                    lag_min=lag,
                    outdoor=rise["outdoor"],
                    start_temp=rise["start_temp"],
                    method=logic.LEARNING_METHOD,
                )
            ]
        )[-logic.MAX_SAMPLES :]
        _LOGGER.info("Learned rise: %.2f °C/h, ignition lag %.0f min", rate, lag)
        self._save()

    def _start_stop(self) -> None:
        """The stove stopped: follow the room to learn the overshoot."""
        temp = self.room_temp
        self._stop = (
            None
            if temp is None
            else {"t0": time.time(), "temp": temp, "peak": temp, "outdoor": self.outdoor_temp}
        )

    def _track_stop(self) -> None:
        stop = self._stop
        if stop is None:
            return
        now = time.time()
        temp = self.room_temp
        if temp is not None:
            stop["peak"] = max(stop["peak"], temp)
        restarted = self.status in logic.IGNITION_STATES
        peak_passed = (
            temp is not None
            and now - stop["t0"] >= 1200
            and temp <= stop["peak"] - logic.STOP_PEAK_DROP
        )
        if not (restarted or peak_passed or now - stop["t0"] >= logic.STOP_OBSERVE_S):
            return
        self._stop = None
        rise = round(max(0.0, stop["peak"] - stop["temp"]), 2)
        self.stop_samples = (
            self.stop_samples
            + [logic.StopSample(timestamp=stop["t0"], rise=rise, outdoor=stop["outdoor"])]
        )[-logic.MAX_SAMPLES :]
        _LOGGER.info("Learned overshoot after stop: +%.1f °C", rise)
        self._save()

    def _update_preheat(self, now: float) -> None:
        """Compute the anticipated start of the next comfort period."""
        self.learned_rate, self.learned_lag = logic.estimate_rate(
            self.rise_samples, self.outdoor_temp
        )
        self.preheat_start = None
        self.preheat_minutes = None
        nxt = self.next_change
        temp = self.room_temp
        applicable = (
            self.mode == logic.MODE_SELECT_AUTO
            and self.comfort_period is False
            and nxt is not None
            and self.setpoints.comfort > self.setpoints.eco
        )
        if applicable and temp is not None:
            target = self.setpoints.comfort - logic.PREHEAT_TARGET_MARGIN
            minutes = logic.preheat_duration_min(
                temp, target, self.learned_rate, self.learned_lag, self.preheat_max_lead_h
            )
            self.preheat_minutes = minutes
            self.preheat_start = nxt - timedelta(minutes=minutes)
        if not (applicable and self.preheat_enabled):
            self.preheating = False
            self._preheat_until = 0.0
            return
        if self.preheating and now < self._preheat_until:
            return  # latched until the comfort period starts
        start = self.preheat_start
        self.preheating = start is not None and start.timestamp() <= now < nxt.timestamp()
        self._preheat_until = nxt.timestamp() if self.preheating else 0.0

    async def _on_remote_work_end(self, _now: Any) -> None:
        if self.mode == logic.MODE_SELECT_REMOTE_WORK:
            await self.async_set_mode(logic.MODE_SELECT_AUTO)

    @callback
    def _on_call_service(self, event: Event) -> None:
        """A user command on the stove (from HA) takes control back."""
        if event.context.user_id is None:
            return
        data = event.data
        if data.get("domain") not in ("climate", "number", "switch"):
            return
        service_data = data.get("service_data") or {}
        targets = service_data.get(ATTR_ENTITY_ID) or []
        if isinstance(targets, str):
            targets = [targets]
        if not {self.climate_id, self.power_id} & set(targets):
            return
        _LOGGER.debug("User command on the stove: %s.%s", data["domain"], data["service"])
        self.memory = replace(self.memory, last_command=time.time())
        if self.firenet:
            self.firenet = False
            self._dismiss_notification()
        if self._resync_unsub:
            self._resync_unsub()
        self._resync_unsub = async_call_later(
            self.hass, USER_COMMAND_RESYNC_S, self._delayed_resync
        )
        self._save()
        self._push()

    async def _delayed_resync(self, _now: Any) -> None:
        self._resync_unsub = None
        self.memory = logic.resync(self._inputs(time.time()), self.memory)
        self._save()
        self._push()

    # ------------------------------------------------------------ evaluate

    async def async_evaluate(self) -> None:
        """Compute the setpoint and power, then regulate."""
        if self._lock.locked():
            return
        async with self._lock:
            now = time.time()
            if self.boost_until and now >= self.boost_until:
                self.boost_until = 0.0
            away = self.mode == logic.MODE_SELECT_AWAY
            max_h = AWAY_FIRENET_MAX_H if away else self.firenet_max_h
            if self.firenet and now - self.firenet_since >= max_h * 3600:
                self._release_firenet_now(now)

            previous_period = self.comfort_period
            self._update_schedule()
            if away and self.away_until is not None and now >= self._away_end(now):
                # Back from holidays: the schedule takes over again (and the
                # anticipated start heats for the arrival when enabled).
                _LOGGER.info("Away mode ends (return at %s)", self.away_return)
                self.mode = logic.MODE_SELECT_AUTO
                self.away_until = None
                if self.firenet:
                    self._release_firenet_now(now)
                self._update_schedule()
                self._save()
            if (
                self.firenet
                and self.mode != logic.MODE_SELECT_AWAY
                and previous_period is not None
                and self.comfort_period is not None
                and previous_period != self.comfort_period
            ):
                # A schedule change gives control back to Home Assistant.
                self._release_firenet_now(now)

            self._update_preheat(now)
            self.setpoint, self.effective_mode = logic.active_setpoint(
                self.mode, True if self.preheating else self.comfort_period, self.setpoints
            )
            self.rate = logic.temperature_rate(list(self._samples))
            temp = self.room_temp
            if temp is not None:
                self.predicted = round(
                    logic.predicted_temperature(temp, self.rate, self.settings), 2
                )

            self.learned_stop_rise = logic.estimate_stop_rise(
                self.stop_samples, self.outdoor_temp
            )
            self.applied_stop_offset = (
                logic.stop_offset(self.learned_stop_rise, self.settings.hysteresis)
                if self.learned_stop_enabled
                else 0.0
            )
            if temp is not None:
                self.calculated_power = logic.compute_power(
                    temp,
                    self.setpoint,
                    self.rate,
                    self.settings,
                    self.boost,
                    self.applied_stop_offset,
                )
            if self.enabled and self.pilot and not self.firenet:
                decision = logic.decide(
                    replace(self._inputs(now), stop_offset=self.applied_stop_offset),
                    self.memory,
                    self.settings,
                )
                self.memory = decision.memory
                self.last_reason = decision.reason
                if decision.firenet_detected:
                    self._activate_firenet(now)
                elif decision.commands:
                    if decision.reason == "retry_command":
                        _LOGGER.warning(
                            "Stove did not apply %s (attempt %d), sending again",
                            decision.commands,
                            self.memory.retries + 1,
                        )
                    else:
                        _LOGGER.debug("Decision %s: %s", decision.reason, decision.commands)
                    await self._execute(decision.commands)
            self._save()
            self._push()

    async def _execute(self, commands: list[tuple[str, object]]) -> None:
        for index, (command, value) in enumerate(commands):
            if index:
                await asyncio.sleep(COMMAND_DELAY_S)
            if command == logic.CMD_POWER:
                domain, service, data = "number", "set_value", {"value": value}
                target = self.power_id
            elif command == logic.CMD_HVAC:
                domain, service, data = "climate", "set_hvac_mode", {"hvac_mode": value}
                target = self.climate_id
            elif command == logic.CMD_PRESET:
                domain, service, data = "climate", "set_preset_mode", {"preset_mode": value}
                target = self.climate_id
            else:
                continue
            try:
                await self.hass.services.async_call(
                    domain,
                    service,
                    {ATTR_ENTITY_ID: target, **data},
                    blocking=True,
                    context=self._context,
                )
            except (HomeAssistantError, ValueError) as err:
                _LOGGER.warning("Command %s=%s failed: %s", command, value, err)

    # ------------------------------------------------------------ FireNet

    def _activate_firenet(self, now: float) -> None:
        self.firenet = True
        self.firenet_since = now
        inputs = self._inputs(now)
        _LOGGER.info(
            "External change detected (mode %s -> %s, power %s -> %s): FireNet priority",
            self.memory.expected_mode,
            logic.real_mode(inputs.hvac, inputs.preset),
            self.memory.expected_power,
            inputs.power,
        )
        self.hass.bus.async_fire(
            EVENT_FIRENET_PRIORITY,
            {"entry_id": self.entry.entry_id, "active": True},
        )
        if self.notifications:
            persistent_notification.async_create(
                self.hass,
                f"{self.name}: the stove was changed outside Home Assistant "
                f"(FireNet app or stove panel). Regulation paused "
                + (
                    f"for at most {AWAY_FIRENET_MAX_H:g} h (Away mode), or until the "
                    "return date or another mode chosen in Home Assistant."
                    if self.mode == logic.MODE_SELECT_AWAY
                    else f"until the next schedule change, at most {self.firenet_max_h:g} h."
                ),
                title="RIKA Regulator: FireNet priority",
                notification_id=self._notification_id,
            )

    def _release_firenet_now(self, now: float) -> None:
        self.firenet = False
        self.memory = logic.resync(self._inputs(now), self.memory)
        self._dismiss_notification()
        self.hass.bus.async_fire(
            EVENT_FIRENET_PRIORITY,
            {"entry_id": self.entry.entry_id, "active": False},
        )

    def _dismiss_notification(self) -> None:
        persistent_notification.async_dismiss(self.hass, self._notification_id)

    async def async_release_firenet(self) -> None:
        """Give control back to Home Assistant."""
        if self.firenet:
            self._release_firenet_now(time.time())
        await self.async_evaluate()

    # ------------------------------------------------------------ setters

    async def async_set_pilot(self, enabled: bool) -> None:
        """Enable/disable the regulation."""
        if enabled == self.pilot:
            return
        self.pilot = enabled
        now = time.time()
        if enabled:
            self.memory = logic.resync(self._inputs(now), self.memory)
        elif not self.firenet:
            await self._hand_back_to_stove()
        await self.async_evaluate()

    async def _hand_back_to_stove(self) -> None:
        """In manual mode the stove never stops by itself: give it back to
        its own Comfort thermostat with the current setpoint."""
        if self._state(self.climate_id) in (None, "off") or self.setpoint is None:
            return
        step = _float(self._attr(self.climate_id, "target_temp_step")) or 1.0
        target = round(round(self.setpoint / step) * step, 1)
        try:
            await self.hass.services.async_call(
                "climate",
                "set_temperature",
                {ATTR_ENTITY_ID: self.climate_id, "temperature": target},
                blocking=True,
                context=self._context,
            )
            await asyncio.sleep(COMMAND_DELAY_S)
            await self.hass.services.async_call(
                "climate",
                "set_preset_mode",
                {ATTR_ENTITY_ID: self.climate_id, "preset_mode": "comfort"},
                blocking=True,
                context=self._context,
            )
        except (HomeAssistantError, ValueError) as err:
            _LOGGER.warning("Could not hand the stove back to its thermostat: %s", err)

    async def async_set_firenet(self, enabled: bool) -> None:
        """Manual FireNet priority switch."""
        if enabled and not self.firenet:
            self.firenet = True
            self.firenet_since = time.time()
            self._save()
            self._push()
        elif not enabled:
            await self.async_release_firenet()

    async def async_set_enabled(self, enabled: bool) -> None:
        """Main on/off switch.

        Off: the stove is switched off and Home Assistant does nothing more
        (no schedule, no anticipated start, no boost) until it is switched on.
        A start from the FireNet app or the stove panel is left alone.
        On: the regulation (or the stove's own Comfort thermostat when the
        regulation is disabled) takes over again."""
        if enabled == self.enabled:
            return
        self.enabled = enabled
        now = time.time()
        if not enabled:
            self.boost_until = 0.0
            self.preheating = False
            self._preheat_until = 0.0
            if self.firenet:
                self._release_firenet_now(now)
            if self._state(self.climate_id) not in (None, "off"):
                await self._execute([(logic.CMD_HVAC, "off")])
            self.memory = replace(self.memory, last_stop=now)
        elif self.pilot:
            self.memory = logic.resync(self._inputs(now), self.memory)
        else:
            await self._start_stove_comfort()
        self._save()
        await self.async_evaluate()

    async def _start_stove_comfort(self) -> None:
        """Regulation disabled: switch the stove on with its own Comfort
        thermostat at the current setpoint."""
        if self.setpoint is None:
            return
        step = _float(self._attr(self.climate_id, "target_temp_step")) or 1.0
        target = round(round(self.setpoint / step) * step, 1)
        for index, (service, data) in enumerate(
            (
                ("set_temperature", {"temperature": target}),
                ("set_preset_mode", {"preset_mode": "comfort"}),
                ("set_hvac_mode", {"hvac_mode": "heat"}),
            )
        ):
            if index:
                await asyncio.sleep(COMMAND_DELAY_S)
            try:
                await self.hass.services.async_call(
                    "climate",
                    service,
                    {ATTR_ENTITY_ID: self.climate_id, **data},
                    blocking=True,
                    context=self._context,
                )
            except (HomeAssistantError, ValueError) as err:
                _LOGGER.warning("Could not switch the stove on (%s): %s", service, err)
                return

    async def async_set_boost(self, enabled: bool) -> None:
        """Boost: 100 % for the configured duration."""
        self.boost_until = (
            time.time() + self.boost_duration_min * 60 if enabled else 0.0
        )
        await self.async_release_firenet()

    async def async_set_learned_stop(self, enabled: bool) -> None:
        """Enable/disable the learned early stop."""
        self.learned_stop_enabled = enabled
        await self.async_evaluate()

    async def async_set_preheat(self, enabled: bool) -> None:
        """Enable/disable the anticipated start."""
        self.preheat_enabled = enabled
        await self.async_evaluate()

    async def async_set_mode(self, mode: str) -> None:
        """Change the heating mode."""
        if mode not in logic.MODE_SELECT_OPTIONS:
            return
        self.mode = mode
        if mode == logic.MODE_SELECT_AWAY:
            self.boost_until = 0.0
            if self.away_until is not None and self.away_until <= time.time():
                self.away_until = None  # stale return date from a previous trip
        else:
            self.away_until = None
        await self.async_release_firenet()

    @property
    def away_return(self) -> datetime | None:
        """Return date of the Away mode (local time), if any."""
        if self.away_until is None:
            return None
        return dt_util.as_local(dt_util.utc_from_timestamp(self.away_until))

    async def async_set_away_return(self, value: datetime) -> None:
        """Set the return date; the Away mode ends then (Auto)."""
        if value.tzinfo is None:
            value = value.replace(tzinfo=dt_util.get_default_time_zone())
        self.away_until = value.timestamp()
        self._save()
        await self.async_evaluate()

    def _comfort_at(self, timestamp: float) -> bool:
        """Whether the schedule is in a comfort period at a given time."""
        if self.schedule_id:
            week = self._ha_week
        else:
            week = self.week
        if week is None:
            return True
        moment = dt_util.as_local(dt_util.utc_from_timestamp(timestamp))
        on, _ = logic.schedule_state(week, moment.weekday(), moment.hour * 60 + moment.minute)
        return on

    def _away_end(self, now: float) -> float:
        """When to leave the Away mode: the return date, or earlier when the
        anticipated start is enabled and the return falls in a comfort period,
        so that the house is warm on arrival."""
        end = self.away_until
        assert end is not None
        temp = self.room_temp
        if not self.preheat_enabled or temp is None or not self._comfort_at(end):
            return end
        rate, lag = logic.estimate_rate(self.rise_samples, self.outdoor_temp)
        minutes = logic.preheat_duration_min(
            temp,
            self.setpoints.comfort - logic.PREHEAT_TARGET_MARGIN,
            rate,
            lag,
            self.preheat_max_lead_h,
        )
        return end - minutes * 60

    def get_number(self, key: str) -> float:
        """Value of a number entity."""
        container, name = NUMBER_FIELDS[key]
        source = self if container == "self" else getattr(self, container)
        return float(getattr(source, name))

    async def async_set_number(self, key: str, value: float) -> None:
        """Change a setpoint or a setting."""
        container, name = NUMBER_FIELDS[key]
        value = round(float(value), 2)  # avoid 21.200000000000003 from 0.1 steps
        if container == "self":
            setattr(self, name, value)
        else:
            setattr(self, container, replace(getattr(self, container), **{name: value}))
        if key in RELEASE_ON_CHANGE:
            await self.async_release_firenet()
        else:
            await self.async_evaluate()

    # ------------------------------------------------------------ state

    @property
    def regulation_state(self) -> str:
        """Summary state for the dashboard."""
        status = self.status
        if not self.enabled:
            return STATE_STOPPED
        if not self.pilot:
            return STATE_DISABLED
        if self.firenet:
            return STATE_FIRENET
        if status is None:
            return STATE_STOVE_UNAVAILABLE
        if status in logic.IGNITION_STATES:
            return STATE_IGNITION
        if status in logic.RUNNING_STATES:
            return STATE_HEATING
        if status in logic.CLEANING_STATES:
            return STATE_CLEANING
        if status in logic.SHUTDOWN_STATES:
            return STATE_SHUTDOWN
        if status in logic.OFF_STATES:
            return STATE_WAITING
        return STATE_STOVE_OTHER

    def diagnostics(self) -> dict[str, Any]:
        """Data for the diagnostics download."""
        return {
            **self._as_dict(),
            "entities": {
                "climate": self.climate_id,
                "power": self.power_id,
                "status": self.status_id,
                "room_temperature": self.room_id,
                "outdoor_temperature": self.outdoor_id,
                "schedule": self.schedule_id,
            },
            "schedule": self.schedule_text,
            "schedule_entity_comfort_ranges": self._ha_week,
            "learning": {
                "rate": self.learned_rate,
                "lag_min": self.learned_lag,
                "stop_rise": self.learned_stop_rise,
                "stop_offset": self.applied_stop_offset,
                "current_rise_points": len(self._rise["points"]) if self._rise else None,
            },
            "runtime": {
                "preheating": self.preheating,
                "preheat_start": self.preheat_start.isoformat() if self.preheat_start else None,
                "comfort_period": self.comfort_period,
                "next_change": self.next_change.isoformat() if self.next_change else None,
                "setpoint": self.setpoint,
                "effective_mode": self.effective_mode,
                "rate": self.rate,
                "predicted": self.predicted,
                "calculated_power": self.calculated_power,
                "last_reason": self.last_reason,
                "regulation_state": self.regulation_state,
                "status": self.status,
                "samples": len(self._samples),
            },
        }


def _restore(cls: type, data: dict[str, Any] | None) -> Any:
    """Rebuild a frozen dataclass from stored data, ignoring unknown keys."""
    if not isinstance(data, dict):
        return cls()
    known = {f.name for f in fields(cls)}
    values = {}
    for key, value in data.items():
        if key not in known:
            continue
        values[key] = value
    return cls(**values)
