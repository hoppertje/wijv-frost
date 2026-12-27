"""Runtime settings: add-on options from /data/options.json plus environment overrides."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

LogLevel = Literal["debug", "info", "warning", "error"]

DEFAULT_PORT = 8099
DEFAULT_HA_URL = "http://supervisor/core"


class Options(BaseModel):
    """Options set by the user in the add-on configuration tab (validated by the Supervisor)."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    log_level: LogLevel = "info"


@dataclass(frozen=True)
class Settings:
    options: Options
    port: int
    data_dir: Path
    config_dir: Path
    frontend_dir: Path | None
    ha_url: str
    ha_token: str | None
    allow_any_client: bool = False
    """Accept /api requests from any address, not only the Ingress proxy (development)."""


class SettingsError(Exception):
    """Raised when the options file exists but cannot be used."""


def load_options(path: Path) -> Options:
    """Read the add-on options. A missing file gives the defaults (local development)."""
    if not path.exists():
        return Options()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return Options.model_validate(raw)
    except (OSError, ValueError, ValidationError) as err:
        raise SettingsError(f"Invalid options file {path}: {err}") from err


def load_settings(env: dict[str, str] | None = None) -> Settings:
    """Build the settings from the environment (WIJV_* variables) and the options file."""
    e = dict(os.environ) if env is None else env
    data_dir = Path(e.get("WIJV_DATA_DIR", "/data"))
    options_path = Path(e.get("WIJV_OPTIONS_FILE", str(data_dir / "options.json")))
    frontend = e.get("WIJV_FRONTEND_DIR")
    return Settings(
        options=load_options(options_path),
        port=int(e.get("WIJV_PORT", str(DEFAULT_PORT))),
        data_dir=data_dir,
        config_dir=Path(e.get("WIJV_CONFIG_DIR", "/config")),
        frontend_dir=Path(frontend) if frontend else None,
        ha_url=e.get("WIJV_HA_URL", DEFAULT_HA_URL).rstrip("/"),
        ha_token=e.get("WIJV_HA_TOKEN") or e.get("SUPERVISOR_TOKEN"),
        allow_any_client=e.get("WIJV_ALLOW_ANY_CLIENT", "").lower() in ("1", "true", "yes"),
    )
