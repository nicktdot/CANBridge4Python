"""CANBridge4Python — a Python library and CLI for the Kemei CAN Bridge 4.

Industrial 4-port isolated CAN bridge/hub (CB04), configured over its USB-CDC
config port. This package implements the device's ASCII config protocol
(discovery, port configuration, ID filter whitelists, ID remapping, routing and
diagnostics) decoded from the vendor KM Tools client and live-verified on
hardware.
"""
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _pkg_version

from .codec import (decode_u32, encode_u32, decode_scalar, encode_scalar,
                    build_read, build_write, parse_response)
from .constants import (BaudMode, DesFrame, FrameType, IdType, DEVICE_ID_WORD,
                        BAUD_PRESETS)
from .device import CANBridge4, DeviceError
from .models import Diagnostics, FilterRule, PortConfig, RemapRule
from .transport import SerialTransport, TransportError

# Single source of truth: pyproject.toml. The literal below is ONLY the
# source-tree fallback (running without installation) and must be kept in
# sync with pyproject on release; tests/test_version.py pins the agreement.
try:
    __version__ = _pkg_version("canbridge4")
except PackageNotFoundError:
    __version__ = "0.1.0"

__all__ = [
    "CANBridge4", "DeviceError", "SerialTransport", "TransportError",
    "PortConfig", "FilterRule", "RemapRule", "Diagnostics",
    "IdType", "FrameType", "DesFrame", "BaudMode",
    "DEVICE_ID_WORD", "BAUD_PRESETS",
    "encode_u32", "decode_u32", "encode_scalar", "decode_scalar",
    "build_read", "build_write", "parse_response",
    "__version__",
]