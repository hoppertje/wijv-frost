"""Check that the version is identical in all five places (docs/30-development.md §7).

Usage: python tools/check_version.py [--tag vX.Y.Z]
With --tag, the tag must equal `v` + the version (used by the release workflow).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEMVER = re.compile(r"^\d+\.\d+\.\d+$")


class VersionError(Exception):
    pass


def _config_yaml(root: Path) -> str:
    text = (root / "addon/wijv-frost/config.yaml").read_text(encoding="utf-8")
    m = re.search(r"""^version:\s*["']?([^"'\s#]+)["']?\s*(?:#.*)?$""", text, re.MULTILINE)
    if not m:
        raise VersionError("addon/wijv-frost/config.yaml: no top-level 'version' key")
    return m.group(1)


def _changelog(root: Path) -> str:
    text = (root / "addon/wijv-frost/CHANGELOG.md").read_text(encoding="utf-8")
    m = re.search(r"^##\s+\[?v?([^\]\s]+)\]?", text, re.MULTILINE)
    if not m:
        raise VersionError("addon/wijv-frost/CHANGELOG.md: no '## X.Y.Z' entry")
    return m.group(1)


def _pyproject(root: Path) -> str:
    data = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    return str(data["project"]["version"])


def _package_json(root: Path) -> str:
    data = json.loads((root / "src/frontend/package.json").read_text(encoding="utf-8"))
    return str(data["version"])


def _version_ts(root: Path) -> str:
    text = (root / "src/frontend/src/version.ts").read_text(encoding="utf-8")
    m = re.search(r"""export\s+const\s+VERSION\s*=\s*["']([^"']+)["']""", text)
    if not m:
        raise VersionError("src/frontend/src/version.ts: no 'export const VERSION = \"...\"'")
    return m.group(1)


def read_versions(root: Path = ROOT) -> dict[str, str]:
    return {
        "addon/wijv-frost/config.yaml": _config_yaml(root),
        "addon/wijv-frost/CHANGELOG.md": _changelog(root),
        "pyproject.toml": _pyproject(root),
        "src/frontend/package.json": _package_json(root),
        "src/frontend/src/version.ts": _version_ts(root),
    }


def check(root: Path = ROOT, tag: str | None = None) -> str:
    """Return the common version, or raise VersionError describing every mismatch."""
    versions = read_versions(root)
    distinct = set(versions.values())
    if len(distinct) != 1:
        lines = "\n".join(f"  {path}: {v}" for path, v in versions.items())
        raise VersionError(f"Versions differ:\n{lines}")
    (version,) = distinct
    if not SEMVER.match(version):
        raise VersionError(f"Version {version!r} is not MAJOR.MINOR.PATCH")
    if tag is not None and tag != f"v{version}":
        raise VersionError(f"Tag {tag!r} does not match version {version!r} (expected v{version})")
    return version


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", help="release tag that must equal v<version>")
    args = parser.parse_args(argv)
    try:
        version = check(tag=args.tag)
    except VersionError as err:
        print(f"Version check failed: {err}", file=sys.stderr)
        return 1
    print(f"Version {version} is consistent in all five places")
    return 0


if __name__ == "__main__":
    sys.exit(main())
