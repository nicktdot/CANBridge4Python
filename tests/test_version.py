"""Version single-sourcing — pyproject is the source of truth."""
import tomllib
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

import canbridge4


def test_version_agrees_with_pyproject():
    pp = tomllib.loads(
        (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text())
    want = pp["project"]["version"]
    try:
        installed = version("canbridge4")
    except PackageNotFoundError:
        installed = None
    if installed is None:
        # source-tree fallback must match pyproject
        assert canbridge4.__version__ == want
    else:
        assert canbridge4.__version__ == installed


def test_version_is_pep440_ish():
    parts = canbridge4.__version__.split(".")
    assert len(parts) >= 2 and all(p.isdigit() for p in parts[:3])
