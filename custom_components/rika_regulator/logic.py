"""Pure regulation logic for RIKA Regulator.

This module has no Home Assistant dependency so it can be unit-tested
directly. The Home Assistant glue (regulator.py) gathers the inputs,
calls :func:`decide` and executes the returned commands.

Principle
---------
* The stove stays in MANUAL mode (climate ``heat`` + preset ``none``) so
  the heating power sent by Home Assistant is really applied.
* Home Assistant is the thermostat: start at ``setpoint - hysteresis``,
  modulate the power, stop at ``setpoint + hysteresis``.
* Every command sent is remembered. If the stove changes without a command
  from Home Assistant (FireNet app, stove panel), the change is reported so
  the regulator can switch to "FireNet priority" and stop interfering.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field, replace
from datetime import time as dt_time

# --- Stove status values (Rika Firenet integration, old and new names) -------

OFF_STATES = frozenset({"stove_off", "standby", "external_request", "off"})
IGNITION_STATES = frozenset({"ignition_on", "starting_up", "ignition", "starting"})
RUNNING_STATES = frozenset({"running"})
CLEANING_STATES = frozenset({"clean", "big_clean"})
SHUTDOWN_STATES = frozenset({"burn_off", "burnoff", "shutdown", "cooling"})
BURNING_STATES = RUNNING_STATES | CLEANING_STATES | IGNITION_STATES

# --- Expected/real stove modes ---------------------------------------------------

MODE_OFF = "off"
MODE_OFF_COMFORT = "off_comfort"
MODE_HEAT = "heat"  # manual mode: heat + preset none
MODE_AUTO = "auto"
MODE_COMFORT = "comfort"
OFF_MODES = frozenset({MODE_OFF, MODE_OFF_COMFORT})

# --- Commands ---------------------------------------------------------------------

CMD_POWER = "power"
CMD_HVAC = "hvac"
CMD_PRESET = "preset"

# --- Constants ----------------------------------------------------------------------

CLOUD_GRACE_S = 180  # time left to the cloud to report a command sent by HA
MODULATION_INTERVAL_S = 300  # minimum time between two power changes
RELAUNCH_RAMP_WIDTH = 0.5  # °C, ramp from power_max to relaunch power
LARGE_OVERSHOOT = 0.5  # stop even before the minimum run time above high + this
RATE_LIMIT = 3.0  # °C/h, clamp of the temperature rate
POWER_FLOOR = 30  # lowest power the stove accepts
POWER_STEP = 5


# --- Data structures ----------------------------------------------------------------


@dataclass(frozen=True)
class Settings:
    """User tunable settings."""

    power_max: float = 80
    power_min: float = 50
    anticipation_min: float = 30
    band: float = 1.0
    hysteresis: float = 0.5
    min_run_min: float = 30
    min_off_min: float = 15
    startup_power: float = 100
    startup_min: float = 5
    relaunch_gap: float = 1.5  # predicted gap giving the relaunch power (°C)
    relaunch_power: float = 100


@dataclass(frozen=True)
class Inputs:
    """Snapshot of the world at decision time."""

    now: float
    room_temp: float | None
    setpoint: float | None
    rate: float  # °C/h
    status: str | None
    hvac: str | None
    preset: str | None
    power: float | None
    boost: bool = False
    stop_offset: float = 0.0  # stop this much before the high threshold (learned)


@dataclass(frozen=True)
class Memory:
    """What Home Assistant last asked the stove (persisted)."""

    expected_mode: str | None = None
    expected_power: float | None = None
    last_command: float = 0.0
    last_power_command: float = 0.0
    last_start: float = 0.0
    last_stop: float = 0.0
    running_since: float = 0.0
    # Last commands sent and the stove state just before them: if the stove
    # is still in that state once the cloud delay is over, the commands were
    # lost (cloud or stove hiccup) and are sent again instead of being taken
    # for a FireNet change.
    pending: list = field(default_factory=list)
    before_mode: str | None = None
    before_power: float | None = None
    retries: int = 0


@dataclass
class Decision:
    """Result of :func:`decide`."""

    memory: Memory
    commands: list[tuple[str, object]] = field(default_factory=list)
    firenet_detected: bool = False
    reason: str = ""


# --- Helpers ---------------------------------------------------------------------------


def clamp(value: float, low: float, high: float) -> float:
    """Clamp ``value`` between ``low`` and ``high``."""
    return max(low, min(high, value))


def round_power(value: float) -> int:
    """Round a power to the stove step and accepted range."""
    value = clamp(value, POWER_FLOOR, 100)
    return int(round(value / POWER_STEP) * POWER_STEP)


def real_mode(hvac: str | None, preset: str | None) -> str | None:
    """Normalise climate state + preset into one mode string."""
    if hvac in (None, "unknown", "unavailable"):
        return None
    preset = (preset or "").lower()
    if hvac == "off":
        return MODE_OFF_COMFORT if preset == "comfort" else MODE_OFF
    if preset == "comfort":
        return MODE_COMFORT
    return hvac


def off_mode_for(preset: str | None) -> str:
    """Mode expected after an "off" command (the preset is kept by the stove)."""
    return MODE_OFF_COMFORT if (preset or "").lower() == "comfort" else MODE_OFF


def predicted_temperature(room_temp: float, rate: float, settings: Settings) -> float:
    """Temperature expected after the anticipation delay."""
    rate = clamp(rate, -RATE_LIMIT, RATE_LIMIT)
    return room_temp + rate * settings.anticipation_min / 60


#: The power reaches power_min this far below the learned early stop point.
STOP_POWER_MARGIN = 0.1


def compute_power(
    room_temp: float,
    setpoint: float,
    rate: float,
    settings: Settings,
    boost: bool = False,
    stop_offset: float = 0.0,
) -> int:
    """Heating power for the current situation.

    * predicted gap >= relaunch_gap: relaunch_power (e.g. in the morning)
    * predicted gap from relaunch_gap - 0.5 °C: ramp from power_max to
      relaunch_power
    * otherwise: linear between power_max and power_min over the band,
      using the predicted temperature. The band ends (power_min) at
      setpoint + band/2, or STOP_POWER_MARGIN below the learned early stop
      point when that comes first, so the stove is back at minimum power
      before it stops.
    """
    if boost:
        return 100
    p_max = clamp(settings.power_max, POWER_FLOOR, 100)
    p_min = min(clamp(settings.power_min, POWER_FLOOR, 100), p_max)
    band = max(settings.band, 0.1)
    predicted = predicted_temperature(room_temp, rate, settings)
    gap = setpoint - predicted
    end = setpoint + band / 2
    if stop_offset > 0:
        stop_at = setpoint + settings.hysteresis - stop_offset
        end = min(end, stop_at - STOP_POWER_MARGIN)
    start = end - band
    relaunch = max(clamp(settings.relaunch_power, POWER_FLOOR, 100), p_max)
    full_gap = max(settings.relaunch_gap, RELAUNCH_RAMP_WIDTH)
    ramp_gap = full_gap - RELAUNCH_RAMP_WIDTH
    if gap >= full_gap:
        power = relaunch
    elif gap > ramp_gap and predicted < start:
        power = p_max + (relaunch - p_max) * (gap - ramp_gap) / RELAUNCH_RAMP_WIDTH
    else:
        ratio = clamp((end - predicted) / band, 0, 1)
        power = p_min + (p_max - p_min) * ratio
    return round_power(power)


def resync(inputs: Inputs, memory: Memory) -> Memory:
    """Take the real stove state as the new reference (no command sent)."""
    return replace(
        memory,
        expected_mode=real_mode(inputs.hvac, inputs.preset),
        expected_power=inputs.power,
        last_command=inputs.now,
        pending=[],
        before_mode=None,
        before_power=None,
        retries=0,
    )


# --- Decision -----------------------------------------------------------------------------


def decide(inputs: Inputs, memory: Memory, settings: Settings) -> Decision:
    """Decide what to do now. Call only when regulation is active
    (pilot on, FireNet priority off)."""
    decision = _decide(inputs, memory, settings)
    if decision.commands and decision.reason != "retry_command":
        decision.memory = replace(
            decision.memory,
            pending=[list(command) for command in decision.commands],
            before_mode=real_mode(inputs.hvac, inputs.preset),
            before_power=inputs.power,
            retries=0,
        )
    return decision


def _commands_lost(inputs: Inputs, memory: Memory) -> bool:
    """True when the stove is exactly as it was before our last commands."""
    if not memory.pending or memory.before_mode is None:
        return False
    if real_mode(inputs.hvac, inputs.preset) != memory.before_mode:
        return False
    return memory.before_power is None or (
        inputs.power is not None and abs(inputs.power - memory.before_power) < 1
    )


def _decide(inputs: Inputs, memory: Memory, settings: Settings) -> Decision:
    now = inputs.now
    mode = real_mode(inputs.hvac, inputs.preset)
    if (
        inputs.room_temp is None
        or inputs.setpoint is None
        or inputs.power is None
        or inputs.status in (None, "unknown", "unavailable")
        or mode is None
    ):
        return Decision(memory, reason="missing_data")

    # 0. Nothing remembered yet: the real state becomes the reference.
    if memory.expected_mode is None:
        return Decision(resync(inputs, memory), reason="initial_sync")

    mismatch = mode != memory.expected_mode or (
        memory.expected_power is not None
        and abs(inputs.power - memory.expected_power) >= 1
    )
    if mismatch and now - memory.last_command < CLOUD_GRACE_S:
        return Decision(memory, reason="waiting_cloud")
    if mismatch and _commands_lost(inputs, memory):
        return Decision(
            replace(memory, last_command=now, retries=memory.retries + 1),
            [tuple(command) for command in memory.pending],
            reason="retry_command",
        )
    if mismatch:
        return Decision(memory, firenet_detected=True, reason="external_change")

    t = inputs.room_temp
    low = inputs.setpoint - settings.hysteresis
    high = inputs.setpoint + settings.hysteresis
    expected = memory.expected_mode
    status = inputs.status

    # 1. Stop at the high threshold (after the minimum run time), earlier by
    #    the learned overshoot after a stop.
    if (
        expected not in OFF_MODES
        and t >= high - inputs.stop_offset
        and (
            now - memory.last_start >= settings.min_run_min * 60
            or t >= high + LARGE_OVERSHOOT
        )
    ):
        return Decision(
            replace(
                memory,
                expected_mode=off_mode_for(inputs.preset),
                last_command=now,
                last_stop=now,
            ),
            [(CMD_HVAC, "off")],
            reason="stop_high_threshold",
        )

    # 2. Stove left in Auto/Comfort and not burning: switch it off,
    #    it will be restarted in manual mode at the low threshold.
    if expected in (MODE_AUTO, MODE_COMFORT) and status not in BURNING_STATES:
        return Decision(
            replace(
                memory,
                expected_mode=off_mode_for(inputs.preset),
                last_command=now,
                last_stop=now,
            ),
            [(CMD_HVAC, "off")],
            reason="stop_not_manual",
        )

    # 3. Stove in Auto/Comfort while burning: switch to manual.
    if expected in (MODE_AUTO, MODE_COMFORT):
        return Decision(
            replace(memory, expected_mode=MODE_HEAT, last_command=now),
            [(CMD_HVAC, "heat"), (CMD_PRESET, "none")],
            reason="to_manual",
        )

    # 4. Start at the low threshold (or boost), stove fully stopped.
    start_power = 100 if inputs.boost else round_power(settings.startup_power)
    if (
        expected in OFF_MODES
        and status in OFF_STATES
        and now - memory.last_stop >= settings.min_off_min * 60
        and (t <= low or (inputs.boost and t < high))
    ):
        return Decision(
            replace(
                memory,
                expected_mode=MODE_HEAT,
                expected_power=start_power,
                last_command=now,
                last_power_command=now,
                last_start=now,
            ),
            [(CMD_POWER, start_power), (CMD_HVAC, "heat"), (CMD_PRESET, "none")],
            reason="start_low_threshold",
        )

    # 5. Modulation while running.
    if expected == MODE_HEAT and status in RUNNING_STATES:
        target = compute_power(
            t, inputs.setpoint, inputs.rate, settings, inputs.boost, inputs.stop_offset
        )
        if (
            now - memory.running_since >= settings.startup_min * 60
            and (now - memory.last_power_command >= MODULATION_INTERVAL_S or inputs.boost)
            and abs(target - inputs.power) >= 1
        ):
            return Decision(
                replace(
                    memory,
                    expected_power=target,
                    last_command=now,
                    last_power_command=now,
                ),
                [(CMD_POWER, target)],
                reason="modulation",
            )

    return Decision(memory, reason="idle")


# --- Setpoint -------------------------------------------------------------------------------

MODE_SELECT_AUTO = "auto"
MODE_SELECT_COMFORT = "comfort"
MODE_SELECT_ECO = "eco"
MODE_SELECT_REMOTE_WORK = "remote_work"
MODE_SELECT_AWAY = "away"
MODE_SELECT_OPTIONS = [
    MODE_SELECT_AUTO,
    MODE_SELECT_COMFORT,
    MODE_SELECT_ECO,
    MODE_SELECT_REMOTE_WORK,
    MODE_SELECT_AWAY,
]


@dataclass(frozen=True)
class Setpoints:
    """Setpoints of each mode (°C)."""

    comfort: float = 21.0
    eco: float = 18.0
    remote_work: float = 21.0
    away: float = 16.0


def active_setpoint(
    mode: str, schedule_on: bool | None, setpoints: Setpoints
) -> tuple[float, str]:
    """Return (setpoint, effective mode). In ``auto`` the schedule decides
    (on = comfort, off = eco); without a schedule, auto means comfort."""
    if mode == MODE_SELECT_AUTO:
        effective = (
            MODE_SELECT_COMFORT
            if schedule_on is None or schedule_on
            else MODE_SELECT_ECO
        )
    else:
        effective = mode
    value = {
        MODE_SELECT_COMFORT: setpoints.comfort,
        MODE_SELECT_ECO: setpoints.eco,
        MODE_SELECT_REMOTE_WORK: setpoints.remote_work,
        MODE_SELECT_AWAY: setpoints.away,
    }.get(effective, setpoints.comfort)
    return value, effective


# --- Temperature rate ------------------------------------------------------------------------


def temperature_rate(
    samples: list[tuple[float, float]], window_s: float = 600, min_span_s: float = 240
) -> float:
    """Least-squares slope (°C/h) of (timestamp, temperature) samples in the
    last ``window_s`` seconds. Returns 0 when there is not enough data."""
    if not samples:
        return 0.0
    end = samples[-1][0]
    points = [(ts, temp) for ts, temp in samples if end - ts <= window_s]
    if len(points) < 2 or points[-1][0] - points[0][0] < min_span_s:
        return 0.0
    n = len(points)
    mean_t = sum(p[0] for p in points) / n
    mean_y = sum(p[1] for p in points) / n
    num = sum((p[0] - mean_t) * (p[1] - mean_y) for p in points)
    den = sum((p[0] - mean_t) ** 2 for p in points)
    if den == 0:
        return 0.0
    return round(num / den * 3600, 2)


# --- Built-in weekly schedule ----------------------------------------------------------------

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
DEFAULT_SCHEDULE = {
    "mon": "06:00-08:30, 17:30-22:30",
    "tue": "06:00-08:30, 17:30-22:30",
    "wed": "06:00-08:30, 17:30-22:30",
    "thu": "06:00-08:30, 17:30-22:30",
    "fri": "06:00-08:30, 17:30-22:30",
    "sat": "07:30-23:00",
    "sun": "07:30-23:00",
}


def _minutes(text: str) -> int:
    hours, _, minutes = text.strip().partition(":")
    h, m = int(hours), int(minutes or 0)
    if not (0 <= h <= 24 and 0 <= m < 60) or (h == 24 and m):
        raise ValueError(text)
    return h * 60 + m


def parse_day(text: str | None) -> list[tuple[int, int]]:
    """Parse ``"06:00-08:30, 17:30-22:30"`` into sorted minute ranges.

    An empty text means no comfort period that day. ``24:00`` is accepted as
    an end time. Raises ``ValueError`` on invalid or overlapping ranges.
    """
    ranges: list[tuple[int, int]] = []
    for part in (text or "").replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        start, sep, end = part.partition("-")
        if not sep:
            raise ValueError(part)
        a, b = _minutes(start), _minutes(end)
        if a >= b:
            raise ValueError(part)
        ranges.append((a, b))
    ranges.sort()
    for (_, end), (start, _) in zip(ranges, ranges[1:], strict=False):
        if start < end:
            raise ValueError("overlap")
    return ranges


def parse_schedule(days: dict[str, str | None]) -> dict[str, list[tuple[int, int]]]:
    """Parse a whole week (invalid days raise ``ValueError`` with the day key)."""
    week = {}
    for day in DAYS:
        try:
            week[day] = parse_day(days.get(day, DEFAULT_SCHEDULE[day]))
        except ValueError as err:
            raise ValueError(day) from err
    return week


def schedule_state(
    week: dict[str, list[tuple[int, int]]], weekday: int, minute: int
) -> tuple[bool, int]:
    """Return (comfort now, minutes until the next change), looking up to
    8 days ahead. ``weekday`` is 0 for Monday; ``minute`` is minutes since
    midnight."""

    def is_on(day: int, m: int) -> bool:
        return any(a <= m < b for a, b in week[DAYS[day % 7]])

    now_on = is_on(weekday, minute)
    # Candidate change points: every range boundary of the next 8 days.
    for offset in range(8):
        day = (weekday + offset) % 7
        points = sorted({p for r in week[DAYS[day]] for p in r} | {0})
        for point in points:
            delta = offset * 1440 + point - minute
            if delta <= 0:
                continue
            nd, nm = (weekday + (offset * 1440 + point) // 1440) % 7, point % 1440
            if point == 1440:
                nd, nm = (day + 1) % 7, 0
            if is_on(nd, nm) != now_on:
                return now_on, delta
    return now_on, -1


# --- Home Assistant schedule helper with a "mode" in each block ---------------------------

#: Values of a block's ``mode`` data that mean comfort (accents and case ignored).
#: A block without ``mode`` data is a comfort block; any other value is eco.
COMFORT_BLOCK_MODES = frozenset(
    {"confort", "comfort", "jour", "day", "home", "maison", "presence", "present", "on"}
)


def _normalise(value: object) -> str:
    text = unicodedata.normalize("NFKD", str(value)).encode("ascii", "ignore").decode()
    return text.strip().lower().replace(" ", "_").replace("-", "_")


def block_is_comfort(data: object) -> bool:
    """True for a schedule block that means comfort (see COMFORT_BLOCK_MODES)."""
    if not isinstance(data, dict) or data.get("mode") in (None, ""):
        return True
    return _normalise(data["mode"]) in COMFORT_BLOCK_MODES


def _block_minutes(value: object, end: bool) -> int:
    """Minutes since midnight of a block bound (``time`` or ``"HH:MM[:SS]"``)."""
    if isinstance(value, dt_time):
        if end and value == dt_time.max:
            return 1440
        minutes = value.hour * 60 + value.minute
        if end and value.second >= 59:
            minutes += 1  # 23:59:59 means midnight
        return minutes
    text = str(value)
    if end and text.startswith(("24:00", "23:59:59")):
        return 1440
    hours, minutes = text.split(":")[:2]
    return int(hours) * 60 + int(minutes)


HA_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def week_from_ha_schedule(config: dict) -> dict[str, list[tuple[int, int]]]:
    """Comfort ranges of each day from ``schedule.get_schedule`` data.

    Blocks whose ``mode`` is not a comfort value are left out, so they count
    as eco. Raises ``ValueError`` on unreadable data."""
    week: dict[str, list[tuple[int, int]]] = {}
    try:
        for day, ha_day in zip(DAYS, HA_WEEKDAYS, strict=True):
            ranges = []
            for block in config.get(ha_day) or []:
                if not block_is_comfort(block.get("data")):
                    continue
                start = _block_minutes(block["from"], end=False)
                stop = _block_minutes(block["to"], end=True)
                if stop > start:
                    ranges.append((start, stop))
            week[day] = sorted(ranges)
    except (AttributeError, KeyError, TypeError, ValueError) as err:
        raise ValueError(str(err)) from err
    return week


# --- Learning of the heating rate & anticipated start ------------------------------------

DEFAULT_RATE = 1.0  # °C/h, used until enough rises are learned
DEFAULT_LAG_MIN = 30.0  # ignition + warm-up before the room starts rising
LEARNING_METHOD = 2  # version of the rise measurement (older samples are dropped)
MIN_RISE_SPAN_S = 900  # at least 15 min between the first gain and the target
MIN_RISE_GAP = 0.8  # °C between the start temperature and the target
LAG_DELTA = 0.2  # first real gain (the sensor jitters by 0.1 °C)
MAX_SAMPLES = 40
RATE_BOUNDS = (0.3, 4.0)
PREHEAT_TARGET_MARGIN = 0.2  # aim at comfort setpoint - margin at the comfort start


@dataclass(frozen=True)
class RiseSample:
    """One learned rise."""

    timestamp: float
    rate: float  # °C/h at high power
    lag_min: float  # minutes from ignition to the first +0.2 °C
    outdoor: float | None
    start_temp: float
    method: int = 1


def analyze_rise(
    points: list[tuple[float, float]], t_ignition: float, start_temp: float, target: float
) -> tuple[float, float] | None:
    """Analyse a rise from ``(timestamp, room temperature)`` points.

    * lag: time from the ignition to the first +0.2 °C (real gain, not jitter);
    * rate: average rise between that first gain and the moment the room
      reaches ``target`` (whatever the power: the modulation is part of a
      real rise, which is what the anticipated start has to predict).

    Returns ``(rate °C/h, lag minutes)`` or ``None`` when the rise is not
    usable (target not reached, too small or too short)."""
    if target - start_temp < MIN_RISE_GAP - 1e-6:
        return None
    eps = 1e-6  # sensor values have one decimal: avoid float rounding issues
    lag = next(((ts, temp) for ts, temp in points if temp >= start_temp + LAG_DELTA - eps), None)
    if lag is None:
        return None
    reach = next(
        ((ts, temp) for ts, temp in points if ts >= lag[0] and temp >= target - eps), None
    )
    if reach is None or reach[0] - lag[0] < MIN_RISE_SPAN_S:
        return None
    rate = round((reach[1] - lag[1]) / ((reach[0] - lag[0]) / 3600), 2)
    if not RATE_BOUNDS[0] <= rate <= RATE_BOUNDS[1]:
        return None
    return rate, round((lag[0] - t_ignition) / 60, 1)


def _median(values: list[float]) -> float:
    ordered = sorted(values)
    mid = len(ordered) // 2
    return ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2


def outdoor_fit(
    pairs: list[tuple[float, float]], outdoor: float | None, sign: int
) -> float | None:
    """Value expected at ``outdoor`` from ``(outdoor, value)`` pairs with a
    linear fit, only when the data allows it (>= 4 pairs over >= 3 °C) and
    the slope has the physical ``sign`` (+1: grows when it is warmer)."""
    if outdoor is None or len(pairs) < 4:
        return None
    xs = [x for x, _ in pairs]
    if max(xs) - min(xs) < 3:
        return None
    n = len(pairs)
    mx = sum(xs) / n
    my = sum(y for _, y in pairs) / n
    den = sum((x - mx) ** 2 for x in xs)
    slope = sum((x - mx) * (y - my) for x, y in pairs) / den
    if slope * sign < 0:
        return None  # unphysical trend: use the median instead
    ys = [y for _, y in pairs]
    return clamp(my + slope * (outdoor - mx), min(ys) * 0.7, max(ys) * 1.3)


def estimate_rate(samples: list[RiseSample], outdoor: float | None) -> tuple[float, float]:
    """(heating rate °C/h, ignition lag minutes) expected now.

    The rate is the median of the learned rises, or a linear fit on the
    outdoor temperature when it is reliable (colder outside = slower)."""
    if not samples:
        return DEFAULT_RATE, DEFAULT_LAG_MIN
    lag = round(_median([s.lag_min for s in samples]), 1)
    fitted = outdoor_fit(
        [(s.outdoor, s.rate) for s in samples if s.outdoor is not None], outdoor, +1
    )
    rate = fitted if fitted is not None else _median([s.rate for s in samples])
    return round(clamp(rate, *RATE_BOUNDS), 2), lag


# --- Learned overshoot after a stop -------------------------------------------------------

STOP_OBSERVE_S = 2 * 3600  # follow the room at most 2 h after a stop
STOP_PEAK_DROP = 0.3  # the peak is passed once the room is this much lower
MAX_STOP_RISE = 1.5


@dataclass(frozen=True)
class StopSample:
    """Rise of the room temperature after a stop."""

    timestamp: float
    rise: float
    outdoor: float | None


def estimate_stop_rise(samples: list[StopSample], outdoor: float | None) -> float:
    """Expected rise after a stop (°C): median, or a fit on the outdoor
    temperature (warmer outside = less losses = bigger rise)."""
    if not samples:
        return 0.0
    fitted = outdoor_fit(
        [(s.outdoor, s.rise) for s in samples if s.outdoor is not None], outdoor, +1
    )
    value = fitted if fitted is not None else _median([s.rise for s in samples])
    return round(clamp(value, 0.0, MAX_STOP_RISE), 2)


def stop_offset(learned_rise: float, hysteresis: float) -> float:
    """How much earlier to stop: the learned rise, keeping the stop at least
    0.1 °C above the setpoint."""
    return round(clamp(learned_rise, 0.0, max(hysteresis - 0.1, 0.0)), 2)


def preheat_duration_min(
    room_temp: float, target: float, rate: float, lag_min: float, max_lead_h: float
) -> float:
    """Minutes needed to reach ``target`` (capped to the maximum lead)."""
    gap = max(0.0, target - room_temp)
    if gap == 0:
        return 0.0
    minutes = lag_min + gap / max(rate, RATE_BOUNDS[0]) * 60
    return round(min(minutes, max_lead_h * 60), 1)
