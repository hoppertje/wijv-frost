# Graph decisions

## Library: Apache ECharts
- License: Apache 2.0. Maintained by the Apache Software Foundation, active development (6.1.0 released May 2026).
- Chosen over uPlot because it has more chart types built in (bars, gauges, heatmaps, calendar) and broader backing. uPlot was the lighter/faster alternative.
- A pinned version is bundled inside the add-on (no CDN), so it keeps working regardless of upstream changes.

## Required features (v1)
- Time axis in local time (time zone from HA, DST-correct); data arrives as unix seconds.
- Multiple charts on one shared page timeline: zoom/pan/crosshair synced (`echarts.connect(group)` + dataZoom).
- Drag/wheel zoom, touch pinch/pan on phone.
- Several sensors per chart (also mixed units, with a second y-axis), legend toggling.
- Raw data drawn as **step lines** (a value holds until the next sample, matching how it is stored); rollup means as normal lines with a min/max band.
- Min/max band from rollups when zoomed out; breaks in the line for gaps.
- Light/dark theme following HA.
- Dutch labels and number formats.

## Dashboards and layout
- Several dashboards, chosen from a dropdown; one is marked default.
- Layout: ordered list of panels, each full, half or one-third width. On a phone every panel is full width. The editor reorders panels with up/down buttons. Drag-resize (gridstack.js) is a later option.

## Time picker
- Presets: last 6 h, 24 h, 7 days, 30 days, this season, this year, custom. Each configured season is also a preset ("Seizoen 2025/26").
- Seasons have their own start and end date (`settings.json`, see 40-config.md). "This season" is the season containing today, otherwise the most recent one.
- Auto-refresh every 60 s when the range ends at "now", only while the page is visible.
- Theme: follows the device's dark/light setting, plus a manual toggle (stored in the browser).

## Panel options (v1)
**Line chart**
- Title.
- Sensors, with automatic colours and an optional custom colour per sensor.
- Y-axis: automatic or a **soft** min/max (the axis shows at least this range but grows when the data goes beyond it).
- Horizontal reference lines (value, label, colour; e.g. dashed at 0 °C).
- Min/max band on/off (shown only when the chart uses rollups).
- Only one unit per chart: the editor only offers sensors with the same unit. A second y-axis may come later.

**Stat**
- Big number + unit + age of the value ("3 min geleden").
- Optional: min and max over the selected range.
- No gauge in v1.

## Panel types
| Version | Panel | Use |
|---|---|---|
| v1 | Line chart (one or more sensors, + min/max band when zoomed out) | How did the value change? Related sensors together |
| v1 | Stat (number, no gauge) | What is it now? |
| later | Gauge with colour ranges | What is it now, at a glance |
| v2 | Calendar heatmap | Whole season / multiple years at a glance |
| v2 | Compare dates (overlay) | Same sensor on different dates, relative time axis, not linked to the page timeline |
| later | Time below threshold (bars, %) | Low priority |

## Resolution
Because storage is event-based, the number of raw values in a range varies a lot (24 h near 0 °C: up to 8,640 per sensor; 24 h in summer: ~288). The server reduces the data **before** sending it, so the browser never receives more than it can show:

1. **Point budget:** ~2,000 points per series (configurable constant). A chart is at most ~2,000 px wide; more points add no visible detail, only transfer and render time on a phone.
2. Count the raw values in the range (cheap: sum of `count` in `rollup_hour`, plus the current hour). If ≤ budget → send raw samples, drawn as a step line.
3. Otherwise pick the **smallest bucket from a fixed ladder** that stays within the budget: 1, 5, 15, 30 min, 1, 3, 6, 12 h, 1 day, 1 week.
4. Each bucket returns **time-weighted mean + min + max**: mean line with a min/max band, so short dips stay visible.
   - Buckets ≥ 1 day: from `rollup_day` (local days, DST-correct).
   - Buckets ≥ 1 h: from `rollup_hour`.
   - Smaller buckets: computed on the fly from `samples` (e.g. 2 weeks at 10 s ≈ 120k rows per sensor, well under a second).
   - Buckets that are entirely a gap return null (line break).
- All series in one chart use the same bucket size.
- The panel shows the resolution in small text ("ruwe data", "per 15 min", "per uur", "per dag").
- ECharts' own `sampling` is not used: reducing on the server keeps responses small over Nabu Casa.

## Export
- **PNG:** ECharts "save as image" per panel.
- **CSV:** what the chart shows (its sensors and the visible range), on a regular time grid using the same bucket size as the chart (e.g. 15 min, 1 h, 1 day). Each cell is the time-weighted mean for that bucket; empty when the bucket is a gap. When the chart shows raw data, the CSV uses a 1-minute grid. `;` separator and decimal comma, so it opens directly in Dutch Excel. UTF-8 with BOM (so Excel shows `°C` correctly); time column in local time, `dd-mm-yyyy HH:MM`.
