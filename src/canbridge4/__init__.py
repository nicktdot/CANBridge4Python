"""CANBridge4Python — a Python library and CLI for the Kemei CAN Bridge 4.

Industrial 4-port isolated CAN bridge/hub (CB04), configured over its USB-CDC
config port. This package implements the device's ASCII config protocol
(discovery, port configuration, ID filter whitelists, ID remapping, routing and
diagnostics) decoded from the vendor KM Tools client and live-verified on
hardware.
"""
import os as _os
from importlib.metadata import PackageNotFoundError
from importlib.metadata import distribution as _distribution
from pathlib import Path as _Path

from .codec import (decode_u32, encode_u32, decode_scalar, encode_scalar,
                    build_read, build_write, parse_response)
from .constants import (BaudMode, DesFrame, FrameType, IdType, DEVICE_ID_WORD,
                        BAUD_PRESETS)
from .device import CANBridge4, DeviceError
from .models import Diagnostics, FilterRule, PortConfig, RemapRule
from .transport import SerialTransport, TransportError

# Single source of truth: pyproject.toml. Trust installed metadata ONLY
# when this module actually belongs to that distribution (Bugbot round 2):
# a source checkout beside an unrelated install reports the fallback, not
# the other install's version. The fallback literal must stay in sync with
# pyproject on release; tests/test_version.py pins the agreement.
_FALLBACK_VERSION = "0.1.0"


def _path_belongs(pkg_root: str, dist_root: str) -> bool:
    # normcase folds Windows case/separators (realpath alone does NOT);
    # is_relative_to avoids the drive-root double-separator startswith bug
    pkg = _Path(_os.path.normcase(_os.path.realpath(pkg_root)))
    root = _Path(_os.path.normcase(_os.path.realpath(dist_root)))
    return pkg.is_relative_to(root)


try:
    _dist = _distribution("canbridge4")
    if _path_belongs(_os.path.dirname(__file__), str(_dist.locate_file(""))):
        __version__ = _dist.version
    else:
        __version__ = _FALLBACK_VERSION
except PackageNotFoundError:
    __version__ = _FALLBACK_VERSION

__all__ = [
    "CANBridge4", "DeviceError", "SerialTransport", "TransportError",
    "PortConfig", "FilterRule", "RemapRule", "Diagnostics",
    "IdType", "FrameType", "DesFrame", "BaudMode",
    "DEVICE_ID_WORD", "BAUD_PRESETS",
    "encode_u32", "decode_u32", "encode_scalar", "decode_scalar",
    "build_read", "build_write", "parse_response",
    "__version__",
]