"""Small helpers so async tests run without an extra pytest plugin."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from pathlib import Path

from wijv_frost.settings import Options, Settings


def make_settings(
    tmp_path: Path,
    frontend_dir: Path | None = None,
    *,
    ha_url: str = "http://127.0.0.1:1",
    ha_token: str = "test",
    allow_any_client: bool = True,
) -> Settings:
    return Settings(
        options=Options(),
        port=0,
        data_dir=tmp_path / "data",
        config_dir=tmp_path / "config",
        frontend_dir=frontend_dir,
        ha_url=ha_url,
        ha_token=ha_token,
        allow_any_client=allow_any_client,
    )


async def until(condition: Callable[[], bool], seconds: float = 5.0) -> None:
    """Poll until `condition()` is true (for effects of background tasks)."""
    for _ in range(int(seconds / 0.01)):
        if condition():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("condition not met in time")
