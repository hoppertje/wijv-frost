"""Tests for tools/check_version.py."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from tools.check_version import ROOT, VersionError, check, main, read_versions

FILES = [
    "addon/wijv-frost/config.yaml",
    "addon/wijv-frost/CHANGELOG.md",
    "pyproject.toml",
    "src/frontend/package.json",
    "src/frontend/src/version.ts",
]


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    for rel in FILES:
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / rel, target)
    return tmp_path


def _set_package_json(root: Path, version: str) -> None:
    path = root / "src/frontend/package.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["version"] = version
    path.write_text(json.dumps(data), encoding="utf-8")


def test_repository_versions_are_consistent() -> None:
    versions = read_versions()
    assert len(set(versions.values())) == 1
    assert main([]) == 0


def test_mismatch_lists_every_place(repo: Path) -> None:
    _set_package_json(repo, "9.9.9")
    with pytest.raises(VersionError) as err:
        check(repo)
    assert "src/frontend/package.json: 9.9.9" in str(err.value)
    assert "pyproject.toml" in str(err.value)


def test_changelog_top_entry_must_match(repo: Path) -> None:
    path = repo / "addon/wijv-frost/CHANGELOG.md"
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("# Changelog\n", "# Changelog\n\n## 0.2.0\n\n- New\n"), "utf-8")
    with pytest.raises(VersionError, match="CHANGELOG"):
        check(repo)


def test_tag_must_equal_version(repo: Path) -> None:
    version = check(repo)
    assert check(repo, tag=f"v{version}") == version
    with pytest.raises(VersionError, match="Tag"):
        check(repo, tag="v99.0.0")
    with pytest.raises(VersionError, match="Tag"):
        check(repo, tag=version)  # missing the leading v


def test_non_semver_is_rejected(repo: Path) -> None:
    version = check(repo)
    short = version.rsplit(".", 1)[0]  # e.g. "1.0.0" -> "1.0"
    for rel in FILES:
        path = repo / rel
        path.write_text(path.read_text(encoding="utf-8").replace(version, short), "utf-8")
    with pytest.raises(VersionError, match=r"MAJOR\.MINOR\.PATCH"):
        check(repo)


def test_missing_version_in_config_yaml(repo: Path) -> None:
    path = repo / "addon/wijv-frost/config.yaml"
    lines = path.read_text(encoding="utf-8").splitlines()
    path.write_text("\n".join(x for x in lines if not x.startswith("version:")), "utf-8")
    with pytest.raises(VersionError, match=r"config\.yaml"):
        check(repo)
