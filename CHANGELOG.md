# Changelog

## 0.4.3
- Power curve follows the learned early stop: when the stove stops before the high
  threshold, the modulation band shifts so that the power is back at its minimum 0.1 °C
  before the stop point (e.g. 50 % at 21.0 °C for a stop at 21.1 °C), instead of stopping
  at 60-65 %.

## 0.4.2
- **Away return** date and time: Away mode ends on its own (back to Auto). With the
  anticipated start enabled, it ends early enough for the house to be at the comfort
  setpoint on arrival.
- In Away mode, a FireNet change keeps priority for 24 h (instead of the FireNet priority
  max duration) and is not cut by schedule changes, so the stove can be controlled from the
  FireNet app without remote access to Home Assistant.

## 0.4.1
- HACS validation now runs with every check enabled. No functional change.

## 0.4.0
- Optional pellet stock package (English, French, German): estimated pellets left, factor
  learned from the refills, low level alert. See `examples/pellet_stock`.
- Full dashboard: 3D hopper whose level follows the consumption, more compact technical,
  regulation and chart cards, advanced settings in a popup.
- No change to the regulation itself.

## 0.3.6
- German translation of the integration (entities, configuration and options).
- Full dark dashboard in English, French and German; German README.
- Clearer descriptions of the outdoor temperature and external schedule options.

## 0.3.5
- Main **On/Off** switch: off switches the stove off and stops everything (schedule,
  anticipated start, boost) until it is switched on again. A start from the FireNet app
  is left alone.
- Brand icon shipped with the integration (Home Assistant 2026.3+).

## 0.3.4
- Schedule helper: each block may carry a `mode` value. Blocks without `mode`, or with
  `mode: comfort` / `confort`, are comfort periods; any other value counts as eco.

## 0.3.3
- A command the stove did not apply (cloud hiccup) is sent again every 3 minutes instead
  of being taken for a FireNet change, which paused the regulation for up to 3 hours.

## 0.3.2
- Setpoints adjustable by 0.1 °C.

## 0.3.1
- More reliable learning of the heating rate (rise measured from the first +0.2 °C to the
  setpoint, outdoor-temperature fit only when physically consistent).
- Learned early stop: the stove stops before the high threshold by the temperature rise
  observed after previous stops.

## 0.3.0
- Learning of the heating rate and anticipated start: the stove starts early enough to
  reach the comfort setpoint at the beginning of the comfort period.

## 0.2.0
- Built-in weekly comfort schedule, or any `schedule` helper.

## 0.1.0
- First version: stove driven in manual mode with a modulated power curve, FireNet
  priority, comfort / eco / remote work / away modes, boost.
