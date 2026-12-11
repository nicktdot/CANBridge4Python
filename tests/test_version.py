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
    root = os.path.realpath(str(dist.locate_file("")))
    pkg = os.path.realpath(os.path.dirname(canbridge4.__file__))
    return dist.version if pkg.startswith(root + os.sep) else None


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
