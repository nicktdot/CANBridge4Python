"""CANBridge4Python — a Python library and CLI for the Kemei CAN Bridge 4.

Industrial 4-port isolated CAN bridge/hub (CB04), configured over its USB-CDC
config port. This package implements the device's ASCII config protocol
(discovery, port configuration, ID filter whitelists, ID remapping, routing and
diagnostics) decoded from the vendor KM Tools client and live-verified on
hardware.
"""
from .codec import (decode_u32, encode_u32, decode_scalar, encode_scalar,
                    build_read, build_write, parse_response)
from .constants import (BaudMode, DesFrame, FrameType, IdType, DEVICE_ID_WORD,
                        BAUD_PRESETS)
from .device import CANBridge4, DeviceError
from .models import Diagnostics, FilterRule, PortConfig, RemapRule
from .transport import SerialTransport, TransportError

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