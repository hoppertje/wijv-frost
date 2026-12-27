"""Backend version, read from the installed package metadata (pyproject.toml)."""

from importlib.metadata import PackageNotFoundError, version


def _read_version() -> str:
    try:
        return version("wijv-frost")
    except PackageNotFoundError:  # running from a source tree without installing
        return "0.0.0"


__version__ = _read_version()
