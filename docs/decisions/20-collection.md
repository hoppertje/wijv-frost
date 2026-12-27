# Collection decisions

How values get from Home Assistant into the database.

## Source: push over WebSocket
- Connect to `ws://supervisor/core/websocket` with `SUPERVISOR_TOKEN`.
- Subscribe to `state_changed`; on (re)connect fetch all current states with `get_states`.
- Keep the latest value per sensor in memory.
- Reconnect with backoff when HA restarts. Time without a connection shows as a gap.

## Sensor types
- Any numeric (decimal) sensor: temperature, humidity, power, pressure, etc.
- Non-numeric states (`unavailable`, `unknown`, text) are not stored as values; they end the current series (gap).
- On/off sensors: not in v1.

## Invalid values (spikes)
- Each sensor has a valid range `valid_min` … `valid_max`. Default for °C: −50 … 80; other units: no limit.
- A value outside the range is ignored, as if no update arrived: the previous value keeps holding (heartbeats continue). Only if it lasts longer than `stale_timeout` does a gap appear.
- This removes the classic DS18B20 error values: −127 °C (read error) and 85 °C (power-on value).
- Ignored values are counted and shown on the status page (not logged per value).
- The InfluxDB import applies the same filter.

## When a value is saved: on change, with time limits
Sensors report irregularly (sometimes often, sometimes rarely when the value is steady), so storage is event-based, not a fixed 1-minute grid.

A new value is saved when:
1. **Change:** `|value - last saved value| >= deadband` **and** at least `min_interval` has passed since the last save; or
2. **Heartbeat:** `max_interval` has passed since the last save (save the current held value, even if unchanged); or
3. **Start of a series:** first valid value after startup, after a gap, or after `unavailable`.

If a change is held back by `min_interval`, the latest value is saved as soon as `min_interval` has passed, so the last value before a steady period is never lost.

### Value-dependent settings (bands)
`deadband` and `min_interval` depend on the current value, so the interesting range (around 0 °C, a few weeks per year) gets more detail than one value per minute.

Default bands for a new temperature sensor (°C):

| Value range | deadband | min_interval |
|---|---|---|
| −20 … 3 °C | 0.02 °C | 10 s |
| 3 … 10 °C | 0.1 °C | 60 s |
| 10 … 100 °C | 0.1 °C | 300 s |
| outside all bands | 0.1 °C | 60 s |

- A band includes its lower bound and excludes its upper bound (3.00 °C falls in 3 … 10).
- `max_interval` (heartbeat) is 5 min for every band.
- Bands can be edited per sensor in the UI. A sensor without bands uses its own deadband/min_interval.
- The band is chosen by the newly received value.
- Timestamps are stored in whole seconds, so `min_interval` is at least 1 s.

### Defaults for a new sensor
- Unit °C: the default bands above.
- Other units: deadband 0.1 (in the sensor's unit), min_interval 60 s, no bands.
- max_interval: 300 s.

## Gaps
- A gap is a period of more than `gap_after` without a saved value. Default `gap_after` = 1.5 × max_interval (7.5 min).
- Gaps depend on the add-on's own heartbeat, **not** on how often a sensor reports. A sensor that sends nothing for an hour, but that HA still shows as available with a valid value, gets a heartbeat with its held value every 5 min. So it shows no gap.
  - Example: sensors deep in the ground that only report when the temperature changes by 0.2 °C, sometimes once an hour. Their line is flat (step) until the next report, without gaps.
- A gap appears only when the add-on cannot vouch for the value: sensor `unavailable`/`unknown`, add-on stopped, no HA connection, or sensor stale (below).
- **Stale sensor:** when HA sends no update at all for `stale_timeout` (per sensor, default: off), heartbeats stop and a gap appears. For devices that silently stop reporting without HA marking them unavailable. For slow sensors such as the ground sensors, leave it off or set it well above their slowest normal interval (e.g. 3 h).
- Graphs show gaps as breaks in the line; rollups do not count gap time.

## Writing
- Saved values are buffered in memory and committed to SQLite once per minute in one transaction.
- Power loss loses at most the last minute.
- During an HA backup the commits pause and the buffer keeps growing (see 30-storage.md).

## Sensor identity
- Every sensor has a stable key chosen once (e.g. `ijsvloer_midden`) and never changed.
- The key points to an HA entity_id, which can be changed in the UI when hardware is replaced or renamed. History continues under the same key.
