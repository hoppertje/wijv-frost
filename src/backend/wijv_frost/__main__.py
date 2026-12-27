"""Entry point: `python -m wijv_frost`. Runs until SIGTERM/SIGINT, then shuts down cleanly."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import signal
import sys

from aiohttp import web

from wijv_frost.app import create_app
from wijv_frost.logging_setup import setup_logging
from wijv_frost.runtime import AddOn
from wijv_frost.settings import Settings, SettingsError, load_settings
from wijv_frost.version import __version__

_LOGGER = logging.getLogger("wijv_frost")


def _install_stop_handlers(stop: asyncio.Event) -> None:
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:  # Windows (local development only)
            signal.signal(sig, lambda *_: loop.call_soon_threadsafe(stop.set))


async def serve(settings: Settings, stop: asyncio.Event) -> None:
    """Startup sequence (spec §2.5), wait for `stop`, then shut down (spec §2.6)."""
    addon = AddOn(settings)
    await addon.open()
    runner = web.AppRunner(create_app(addon), access_log=None)
    await runner.setup()
    try:
        await web.TCPSite(runner, port=settings.port).start()
        await addon.start()
        await stop.wait()
        _LOGGER.info("Stopping")
    finally:
        await addon.close()
        await runner.cleanup()


async def _main(settings: Settings) -> None:
    stop = asyncio.Event()
    _install_stop_handlers(stop)
    await serve(settings, stop)


def main() -> None:
    try:
        settings = load_settings()
    except SettingsError as err:
        setup_logging("info")
        _LOGGER.error("%s", err)
        sys.exit(1)
    setup_logging(settings.options.log_level)
    _LOGGER.debug("WIJV FROST %s starting on port %d", __version__, settings.port)
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(_main(settings))


if __name__ == "__main__":
    main()
