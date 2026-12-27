"""Logging to stdout (the add-on log) at the level chosen in the add-on options."""

from __future__ import annotations

import logging
import sys

from wijv_frost.settings import LogLevel

_LEVELS: dict[LogLevel, int] = {
    "debug": logging.DEBUG,
    "info": logging.INFO,
    "warning": logging.WARNING,
    "error": logging.ERROR,
}


def setup_logging(level: LogLevel) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s (%(name)s) %(message)s", "%Y-%m-%d %H:%M:%S")
    )
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(_LEVELS[level])
    # aiohttp logs every request at info; keep the add-on log minimal (spec 6.7).
    logging.getLogger("aiohttp.access").setLevel(max(_LEVELS[level], logging.WARNING))


class RepeatedError:
    """Logs an identical repeated error once, then a summary when it stops (spec §6.7)."""

    def __init__(self, logger: logging.Logger, what: str) -> None:
        self._logger = logger
        self._what = what
        self._count = 0
        self._message: str | None = None

    @property
    def active(self) -> bool:
        return self._count > 0

    def failed(self, message: str) -> None:
        if self._count == 0 or message != self._message:
            self._logger.error("%s failed: %s", self._what, message)
            self._message = message
        self._count += 1

    def recovered(self) -> None:
        if self._count:
            self._logger.info("%s works again after %d failed attempts", self._what, self._count)
        self._count = 0
        self._message = None
