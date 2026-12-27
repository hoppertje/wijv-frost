from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from wijv_frost.logging_setup import setup_logging
from wijv_frost.settings import DEFAULT_HA_URL, LogLevel, SettingsError, load_settings


def test_defaults_without_options_file(tmp_path: Path) -> None:
    settings = load_settings({"WIJV_DATA_DIR": str(tmp_path)})
    assert settings.options.log_level == "info"
    assert settings.port == 8099
    assert settings.ha_url == DEFAULT_HA_URL
    assert settings.ha_token is None
    assert settings.frontend_dir is None
    assert settings.allow_any_client is False


def test_reads_options_and_environment(tmp_path: Path) -> None:
    (tmp_path / "options.json").write_text(json.dumps({"log_level": "debug"}), encoding="utf-8")
    settings = load_settings(
        {
            "WIJV_DATA_DIR": str(tmp_path),
            "WIJV_PORT": "9000",
            "WIJV_HA_URL": "http://localhost:8123/",
            "SUPERVISOR_TOKEN": "abc",
            "WIJV_FRONTEND_DIR": str(tmp_path / "dist"),
            "WIJV_ALLOW_ANY_CLIENT": "1",
        }
    )
    assert settings.allow_any_client is True
    assert settings.options.log_level == "debug"
    assert settings.port == 9000
    assert settings.ha_url == "http://localhost:8123"
    assert settings.ha_token == "abc"
    assert settings.frontend_dir == tmp_path / "dist"


def test_invalid_log_level_is_an_error(tmp_path: Path) -> None:
    (tmp_path / "options.json").write_text(json.dumps({"log_level": "loud"}), encoding="utf-8")
    with pytest.raises(SettingsError):
        load_settings({"WIJV_DATA_DIR": str(tmp_path)})


@pytest.mark.parametrize(
    ("level", "expected"),
    [("debug", logging.DEBUG), ("info", logging.INFO), ("error", logging.ERROR)],
)
def test_setup_logging_sets_root_level(level: LogLevel, expected: int) -> None:
    setup_logging(level)
    assert logging.getLogger().level == expected
    assert logging.getLogger("aiohttp.access").level >= logging.WARNING
