# Scope decisions

## Goal
Store sensor data of the Winterswijk ice rink for 5+ years and show it in graphs that share one timeline (zoom/pan together, like Grafana). Fully replaces InfluxDB + Grafana; the old system is not kept running or integrated.

## Users and access
- You plus a few rink staff/volunteers, each with their own (non-admin) HA account.
- UI via Ingress in the HA sidebar, with `panel_admin: false` so non-admins see it.
- No access without an HA account (no public/kiosk view).
- Everyone who can open the panel can also edit sensors and dashboards.
- Remote access through Nabu Casa / HA Companion app works via Ingress.

## Devices
- Viewing: phone and desktop (responsive, touch zoom/pan).
- Editing (sensors, dashboards): desktop only; it does not need to be comfortable on a phone.

## Language and formats
- UI in Dutch. 24-hour clock, dd-mm-yyyy, decimal comma.

## Platform
- One HA instance, one rink. No multi-site support.
- HA OS runs in VirtualBox on a mini-PC; 15+ GB free, the VM disk can be enlarged.
- Build for amd64 only.

## Version 1 (must-have)
1. Collector + storage + sensor picker
2. Line charts on a shared page timeline (zoom/pan/crosshair)
3. Dashboard editor in the UI
4. Stat/gauge panel (current value)
5. One-time import of the old InfluxDB v1 data (export file is ready, provided later)
6. CSV and PNG export

## Later (v2+)
- Calendar heatmap
- Compare dates (overlay chart)
- Statistics like time below a threshold (low priority)
- On/off (state) sensors, if needed

## Out of scope
- ~~Backfill from HA history (the add-on runs whenever HA runs).~~ Reopened: a manual HA history import is now in scope (spec §3.8).
- Alerts about sensor values (stay in HA automations). The add-on only notifies about its own problems (90-deploy.md).
- Automatic data deletion (retention is unlimited).
- Git operations by the add-on (you manage the config in git yourself).
