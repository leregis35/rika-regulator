# RIKA Regulator

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/integration)
[![Validate](https://github.com/leregis35/rika-regulator/actions/workflows/validate.yml/badge.svg)](https://github.com/leregis35/rika-regulator/actions/workflows/validate.yml)
[![Tests](https://github.com/leregis35/rika-regulator/actions/workflows/tests.yml/badge.svg)](https://github.com/leregis35/rika-regulator/actions/workflows/tests.yml)

🇫🇷 [Version française](README.fr.md) · 🇩🇪 [Deutsche Version](README.de.md)

Smart regulation of a **RIKA pellet stove** in Home Assistant, on top of the
[Rika Firenet](https://github.com/antibill51/rika-firenet-custom-component) integration.

RIKA stoves in Comfort mode run as a simple on/off thermostat: they start at
`setpoint − hysteresis`, run until `setpoint + hysteresis`, and overshoot.
RIKA Regulator turns Home Assistant into the thermostat and **modulates the
power** so the room reaches the setpoint gently and stays there, with fewer
start/stop cycles and less pellet consumption.

<p align="center">
  <img src="https://raw.githubusercontent.com/leregis35/rika-regulator/main/docs/screenshots/main.png" width="260" alt="Main view">
  <img src="https://raw.githubusercontent.com/leregis35/rika-regulator/main/docs/screenshots/curves.png" width="260" alt="Temperature and power curves">
  <img src="https://raw.githubusercontent.com/leregis35/rika-regulator/main/docs/screenshots/regulation.png" width="260" alt="Regulation">
</p>
<p align="center">
  <img src="https://raw.githubusercontent.com/leregis35/rika-regulator/main/docs/screenshots/pellets.png" width="260" alt="Pellets and outdoor temperature">
  <img src="https://raw.githubusercontent.com/leregis35/rika-regulator/main/docs/screenshots/settings.png" width="260" alt="Settings">
</p>
<p align="center"><sub>The full dashboard from the examples folder (French labels shown; English and German versions included).</sub></p>

## Features

- **Manual mode driven by Home Assistant**: the power sent by HA is really applied.
- **Start / stop with hysteresis**, minimum run and off times (protects the igniter).
- **100 % for 5 minutes after each start** (clean ignition), then modulation.
- **Anticipated modulation**: the power is computed on the temperature *predicted*
  N minutes ahead, on a band centred on the setpoint, so the stove slows down
  *before* reaching the setpoint.
- **Relaunch**: 100 % when far from the setpoint (e.g. morning), with a ramp.
- **FireNet priority**: any change made in the FireNet app or on the stove is
  detected and the regulation steps aside automatically. Control comes back at
  the next schedule change, after a maximum duration, or when you act in HA.
- **Modes**: Auto (schedule), Comfort, Eco, Remote work (ends automatically at a
  set time), Away. **Boost** button.
- **Away return**: set the return date and time before leaving; Away mode ends on its own
  (back to Auto) and, with the anticipated start, the house is at the comfort setpoint when
  you arrive. In Away mode a FireNet change (to come home early, for example) keeps priority
  for **24 h** instead of 3 h, across schedule changes; then Home Assistant takes over again.
- **Safe hand-back**: disabling the regulation puts the stove back in its own
  Comfort thermostat (in manual mode a RIKA never stops by itself).
- Configured from the UI, in English, French and German, diagnostics download.

## Requirements

- Home Assistant 2024.11 or newer.
- The [Rika Firenet](https://github.com/antibill51/rika-firenet-custom-component)
  integration, with the stove exposed as a `climate` entity supporting the
  `heat` mode and the `none` / `comfort` presets.

## Installation

### Home Assistant 2026.11 and newer (Marketplace)

Since 2026.11, HACS is built into Home Assistant as the **Marketplace**.

1. **Settings → Marketplace → Add from link** → `https://github.com/leregis35/rika-regulator`
   (category **Integration**).
2. Install **RIKA Regulator**.

### Older versions (HACS)

1. HACS → ⋮ → **Custom repositories** → add `https://github.com/leregis35/rika-regulator`
   with the category **Integration**.
2. Install **RIKA Regulator** and restart Home Assistant.

### Manual

Copy `custom_components/rika_regulator` into your `config/custom_components`
folder and restart Home Assistant.

## Configuration

**Settings → Devices & services → Add integration → RIKA Regulator**

1. Give a name and pick the stove (`climate` entity of Rika Firenet).
2. Check the entities pre-filled from the stove device:
   heating power (`number.…_heating_power`), status (`sensor.…_stove_status`),
   room temperature, and optionally an outdoor temperature.
3. Turn on the **Regulation** switch.

Options (**Configure** on the integration): entities, end time of the Remote work
mode (default 17:30), boost duration (default 30 min), notifications, then the
**comfort schedule**.

### Comfort schedule

The integration has a **built-in weekly schedule**: one line per day with the
comfort periods, for example `06:00-08:30, 17:30-22:30`. In **Auto** mode the
Comfort setpoint applies during these periods and the Eco setpoint outside them;
leave a day empty for Eco all day. Defaults: weekdays `06:00-08:30, 17:30-22:30`,
weekend `07:30-23:00`. The **Comfort period** binary sensor shows the current
period and the next change.

Prefer the graphical editor of the Home Assistant *Schedule* helper? Select it as
**External schedule** in the options: it then replaces the built-in schedule
(on = Comfort, off = Eco). Each block may carry a `mode` value ("Advanced settings" →
additional data): a block without `mode`, or with `mode: comfort` (or `confort`), is a
Comfort period; any other value (`night`, `eco`, `away`…) counts as Eco. A schedule that
is on 24/7 with `comfort` and `night` blocks therefore works, anticipated start included.

## Anticipated start (learning)

RIKA Regulator **learns how fast your room heats up**: each time the stove
starts (whoever starts it: the integration, a YAML automation, the FireNet app in
manual mode), it measures the ignition delay (until the first +0.2 °C) and the
average rise from then until the room reaches the setpoint − 0.2 °C, together with
the outdoor temperature. Rises of less than 0.8 °C and rises made in the stove's
own Comfort mode are ignored. Learning works even when the **Regulation** switch is off.

With the **Anticipated start** switch on (off by default), in Auto mode the stove
starts *before* the next comfort period so that the room is at the comfort setpoint
(− 0.2 °C) when the period begins:

`start = comfort start − (ignition delay + gap ÷ learned rate)`, capped by
**Anticipated start max lead** (default 3 h). The target time is the start of the
next comfort period of the schedule (built-in or external), so each day follows its
own schedule. Until rises are learned, the default is 1 °C/h and 30 minutes of
ignition; with 4 rises or more over at least 3 °C of outdoor temperature, the rate
follows the outdoor temperature (only if it is slower when colder, as it must be).

## Learned early stop

After a stop, the heat stored in the stove keeps warming the room, especially in
mild weather (measured: +0.0 °C at 2 °C outside, up to +1.1 °C at 11 °C). RIKA
Regulator learns this rise after each stop and, with **Learned early stop** on
(default), stops earlier by that amount, keeping the stop at least 0.1 °C above the
setpoint. The **Learned rise after stop** sensor shows the value and the offset applied.

The **Learned heating rate** sensor (attributes: number of rises, ignition delay,
last rises) and **Anticipated start time** show what the integration would do,
even before you enable it.

## Entities

| Entity | Role |
|---|---|
| `switch` On/Off | Main switch: off = stove switched off and everything stopped (schedule, anticipated start, boost); a start from the FireNet app is left alone |
| `switch` Regulation | Enables the regulation (off = stove back to its own Comfort thermostat) |
| `switch` FireNet priority | On while a FireNet/stove change is respected; turn off to give control back to HA |
| `switch` Learned early stop | Stops earlier by the learned rise after a stop (on by default) |
| `switch` Anticipated start | Starts before the comfort period using the learned heating rate (off by default) |
| `switch` Boost | 100 % for the boost duration (starts the stove if below the high threshold) |
| `select` Mode | Auto (schedule) · Comfort · Eco · Remote work · Away |
| `binary_sensor` Comfort period | On during a comfort period (attribute `next_change`) |
| `number` Comfort / Eco / Remote work / Away setpoint | Setpoints of each mode |
| `number` Maximum / Minimum power | Modulation range (default 80 % / 50 %) |
| `number` Inertia anticipation | Prediction horizon (default 30 min) |
| `number` Modulation band | Width of the band centred on the setpoint (default 1.0 °C); with the learned early stop it ends 0.1 °C before the stop point |
| `number` Hysteresis | Start at setpoint − h, stop at setpoint + h (default 0.5 °C) |
| `number` Minimum run / off time | Default 30 min / 15 min |
| `number` Startup power / duration | Power right after ignition and how long it is kept (default 100 % / 5 min) |
| `number` Relaunch gap / power | Predicted gap from which the relaunch power is used (default 1.5 °C / 100 %); set the relaunch power equal to the maximum power to disable it |
| `number` FireNet priority max duration | Default 3 h |
| `sensor` Active setpoint | With the effective mode and the thresholds as attributes |
| `sensor` Calculated power | Power the regulation wants |
| `sensor` Predicted temperature | Temperature expected after the anticipation delay |
| `sensor` Temperature rate | °C/h over the last 10 minutes |
| `sensor` Learned heating rate | °C/h expected now, with the learned rises as attributes |
| `sensor` Learned rise after stop | °C the room still gains after a stop, with the offset applied |
| `sensor` Anticipated start time | When the stove would start for the next comfort period |
| `sensor` Regulation state | disabled, FireNet priority, ignition, heating, cleaning, shutdown, waiting… |

## How it works

- **Start** when the room is at or below `setpoint − hysteresis` and the stove is
  fully off (and the minimum off time has elapsed): power 100 %, mode manual.
- **Stop** (`climate` off) at `setpoint + hysteresis`, after the minimum run time
  (immediately if the room is 0.5 °C above the high threshold).
- **Power** (after the startup phase, every 5 minutes):

  | Predicted gap to setpoint | Power |
  |---|---|
  | ≥ relaunch gap (1.5 °C) | relaunch power (100 %) |
  | relaunch gap − 0.5 °C → relaunch gap | ramp from max to relaunch power |
  | setpoint − band/2 | max |
  | setpoint | (max + min) / 2 |
  | ≥ setpoint + band/2 | min |

  Example, setpoint 21 °C, max 80 %, min 50 %, anticipation 30 min, band 1 °C:
  20.0 °C stable → 80 %; 20.5 °C rising 1 °C/h → 65 %; 21.0 °C stable → 65 %;
  21.3 °C stable → 55 %.

- **FireNet priority**: every command sent by HA is remembered. If the stove mode
  or power differs from it for more than 3 minutes, the change came from outside
  (FireNet app, stove panel): the regulation pauses and a notification is shown.
  It resumes at the next schedule change (built-in or external), after the maximum duration, when you
  change the mode, a setpoint or the boost in HA, or when you send a command to
  the stove from HA. The event `rika_regulator_firenet_priority`
  (`entry_id`, `active`) is fired on each change.

## Tuning

Every value of the power curve is an entity of the device (Configuration section):
startup power and duration, relaunch gap and power, maximum and minimum power,
anticipation, band and hysteresis.

- Overshoot after heating up → raise the **anticipation** (40 min) or lower the
  **maximum power**.
- The room settles below the setpoint → raise the **minimum power** slightly.
- Too many start/stop cycles in mild weather → that is the minimum power being
  above the house needs; widen the **hysteresis** or accept the cycles.
- Avoid minimum powers below 45–50 %: long runs at very low power can foul the burn pot.

## Dashboards

- [`examples/dashboard.yaml`](examples/dashboard.yaml): a simple dashboard with
  built-in cards only.
- The full dark dashboard with orange flames, in three languages:
  [English](examples/dashboard-rika-en.yaml),
  [Français](examples/dashboard-rika-fr.yaml),
  [Deutsch](examples/dashboard-rika-de.yaml). Main On/Off button, thermostat card, mode
  buttons, setpoints with +/−, planning, pellet and temperature charts,
  power curves, technical state and settings. Requires the HACS frontend cards
  `button-card`, `card-mod`, `layout-card`, `apexcharts-card` and `browser_mod`.
  Replace `my_stove` with your stove name and `sensor.outdoor_temperature` with
  your outdoor sensor. For the flames background, copy
  [`examples/rika_background.png`](examples/rika_background.png) to
  `/config/www/rika_background.png` (optional: a CSS black and orange background
  is used otherwise; you can also use your own image).

Entity ids depend on the name and on the language used when the integration was
added: check them in **Settings → Devices & services → RIKA Regulator**.

## Pellet stock (3D hopper)

<p align="center">
  <img src="https://raw.githubusercontent.com/leregis35/rika-regulator/main/docs/screenshots/hopper.png" width="520" alt="3D pellet hopper">
</p>

An optional Home Assistant package estimates the pellets left in the hopper, shown by a
3D hopper in the full dashboard. No sensor is needed in the hopper: the stock is worked
out from the FireNet consumption counter, corrected by a factor learned from your refills.

1. Copy [`examples/pellet_stock/pellet_stock_en.yaml`](examples/pellet_stock/pellet_stock_en.yaml)
   (also in [French](examples/pellet_stock/pellet_stock_fr.yaml) and
   [German](examples/pellet_stock/pellet_stock_de.yaml)) to `/config/packages/`, set your stove
   name, hopper capacity (40 kg by default), bag weight and alert level, then restart.
2. Fill the hopper to the brim and press **Hopper full**.
3. At each refill, press **Bag poured** for a whole bag or correct **Poured since last full
   hopper**. When the hopper is full to the brim, press **Hopper full**.

The factor applies once 60 kg have been counted by FireNet between full hoppers. An alert is
sent at 30 % (a Home Assistant notification by default; the file explains how to get it on
your phone). The level is an estimate, and the shape of the hopper is schematic.

## Migrating from the YAML package

If you used the `RIKA - Régulation HA` YAML package: install the integration,
copy your setpoints and settings into the new entities, **then remove the YAML
package** (two regulations must never run at the same time) and restart.

## Disclaimer

This integration sends commands to a heating appliance. It does not replace the
stove's own safety devices. Use it at your own risk and keep an eye on it the first days.

## License

MIT
