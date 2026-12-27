# WIJV FROST

**Frozen Rink Observation & Sensor Timeline**: a Home Assistant app (add-on) that stores sensor data for the long term and shows it in linked graphs. It is built for the ice rink in Winterswijk, the Netherlands, where it replaces InfluxDB + Grafana.

## Features

- Collects sensor values from Home Assistant into a single SQLite database, with configurable detail per unit.
- Dashboards whose graphs share one timeline: zoom or pan one and the others follow.
- Imports old InfluxDB data and Home Assistant's own history.
- Exports graphs to CSV and PNG.
- Runs in the Home Assistant sidebar, for admins and non-admins.

The user interface is in Dutch; the documentation is in English.

## Installation

Requires Home Assistant with support for apps (add-ons), on an `amd64` machine.

[![Open your Home Assistant instance and show the WIJV FROST app.](https://my.home-assistant.io/badges/supervisor_app.svg)](https://my.home-assistant.io/redirect/supervisor_app/?app=147fd245_wijv_frost&repository_url=https%3A%2F%2Fgithub.com%2Fhoppertje%2Fwijv-frost)

1. Select the button above (Home Assistant 2026.2 or newer) and confirm adding the repository.
2. Install **WIJV FROST**, turn on **Back up before update** and start the app.
3. Open **Grafieken** in the sidebar.

Without the button: go to **Settings → Apps → Install app**, open the top-right menu, select **Repositories** and add exactly `https://github.com/hoppertje/wijv-frost`. Then find **WIJV FROST** in the app store.

Setup, imports, backups and troubleshooting are covered in the [administrator guide](addon/wijv-frost/DOCS.md).

## Development

The backend is Python (aiohttp, SQLite); the frontend is TypeScript (Preact, ECharts). After the [one-time setup](docs/30-development.md#22-set-up), this starts the app with a simulated Home Assistant and 30 days of sample data:

```sh
python -m tools.dev --seed
```

Then open http://localhost:5173. The specification and design decisions are in the [documentation index](docs/README.md).

## License

[MIT](LICENSE)
