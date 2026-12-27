"""Version single-sourcing — pyproject is the source of truth.

No tomllib (Python 3.11+): the project supports >=3.10, so the version
line is read with a regex (Bugbot round 2).
"""
import os
import re
from importlib.metadata import PackageNotFoundError, distribution
from pathlib import Path

import canbridge4

PYPROJECT = Path(__file__).resolve().parents[1] / "pyproject.toml"


def _pyproject_version() -> str:
    m = re.search(r'^version\s*=\s*"([^"]+)"', PYPROJECT.read_text(), re.M)
    assert m, "version line not found in pyproject.toml"
    return m.group(1)


def _own_metadata_version():
    """Installed metadata version, only if the imported module is from it."""
    try:
        dist = distribution("canbridge4")
    except PackageNotFoundError:
        return None
    root = str(dist.locate_file(""))
    pkg = os.path.dirname(canbridge4.__file__)
    return dist.version if canbridge4._path_belongs(pkg, root) else None


def test_version_agrees_with_source_of_truth():
    own = _own_metadata_version()
    if own is not None:
        assert canbridge4.__version__ == own
    else:
        # source tree (or foreign install): fallback must match pyproject
        assert canbridge4.__version__ == _pyproject_version()


def test_version_is_pep440_ish():
    parts = canbridge4.__version__.split(".")
    assert len(parts) >= 2 and all(p.isdigit() for p in parts[:3])


def test_path_belongs_case_and_drive_root(monkeypatch):
    # issue #42: Windows case differences and a drive-root trailing
    # separator must not break the distribution-ownership check. Simulate
    # Windows semantics with ntpath.normcase + PureWindowsPath, and pin
    # realpath to identity: on POSIX it would prefix the cwd, embedding a
    # second "c:" component that pathlib < 3.12 parses differently (CI
    # 3.10/3.11 failure). Clean synthetic paths parse identically on all
    # supported versions.
    import ntpath
    from pathlib import PureWindowsPath
    monkeypatch.setattr(os.path, "normcase", ntpath.normcase)
    monkeypatch.setattr(os.path, "realpath", lambda p: p)
    monkeypatch.setattr(canbridge4, "_Path", PureWindowsPath)
    assert canbridge4._path_belongs("C:\\Site-Packages\\canbridge4",
                                    "C:\\SITE-PACKAGES\\")
    assert canbridge4._path_belongs("C:\\Site-Packages\\canbridge4",
                                    "C:\\site-packages")
    assert not canbridge4._path_belongs("C:\\other\\canbridge4",
                                        "C:\\site-packages")


def test_trailing_separator_root_matches(monkeypatch):
    # issue #42: startswith(root + sep) never matched a root already ending
    # in a separator; the real import path must tolerate it
    import importlib
    import importlib.metadata as md
    real_root = os.path.dirname(os.path.dirname(canbridge4.__file__))

    class FakeDist:
        version = "9.9.9"

        def locate_file(self, p):
            return real_root + os.sep

    monkeypatch.setattr(md, "distribution", lambda name: FakeDist())
    importlib.reload(canbridge4)
    try:
        assert canbridge4.__version__ == "9.9.9"
    finally:
        monkeypatch.undo()
        importlib.reload(canbridge4)
