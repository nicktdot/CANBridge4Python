"""Register map, enums and fixed tables for the CAN Bridge 4 (CB04).

All wire facts here were live-verified against the device and the vendor
KM Tools client. See ``docs/protocol.md`` for the full reference.
"""
from __future__ import annotations

from enum import IntEnum

# --- device identity -------------------------------------------------------
DEVICE_ID_WORD = 0xCB04          # CAN Bridge 4 (CB02/CB03 are the 2/3-port variants)
CONFIG_BAUD = 115200             # USB-CDC config port, 8N1
HANDSHAKE_READ = (0x1, 1)        # >R,1,1;  -> <R,1000,1000,<id word>;

# --- config register space (hex addresses used by >R / >W) -----------------
REG_ID = 0x1                     # device id / handshake
REG_PORT = 0x2                   # sub 1..4 = CAN0..CAN3 port record (20 B)
REG_MIRROR = 0x3                 # sub 1..4 = CAN0..CAN3 diagnostic mirror (28 B)
REG_FILTER = {0: 0x4, 1: 0x6, 2: 0x8, 3: 0xA}   # per-port filter table, sub N = rule N (11 B)
REG_REMAP = {0: 0x5, 1: 0x7, 2: 0x9, 3: 0xB}    # per-port remap table, sub N = rule N (18 B)
# REG_REMAP[3]=0xB LIVE-VERIFIED 2027-01-01 (issues #4/#25): vendor-client
# CAN3 remap add/edit/clear all wrote reg 0xB sub N with read-back verified.
# The page's port is the TARGET; the rule's src_port field is the source.
REG_STATUS = 0x81                # CAN-core status page (4 B); echo is "8100"
                                 # (right-padded token, NOT 0x81<<12 — see codec)
REG_EXPORT = 0xB                 # alias of REG_REMAP[3]: the config export just
                                 # walks the normal tables — there is NO separate
                                 # export aggregate (live-verified 2027-01-01, #25)

PORT_COUNT = 4
MAX_RULES = 100                  # filter and remap rules per port

# --- record sizes ----------------------------------------------------------
PORT_RECORD_LEN = 20
FILTER_RULE_LEN = 11
REMAP_RULE_LEN = 18
MIRROR_LEN = 28

# --- baud presets (bps). The wire stores the bps value itself, u32 LE,
#     per-byte nibble-swapped (same encoding as IDs/counts). ---------------
BAUD_PRESETS = (5000, 10000, 20000, 50000, 100000, 125000, 250000,
                500000, 800000, 1000000)
BAUD_MIN = 5000
BAUD_MAX = 1000000
CAN_CLOCK_HZ = 72_000_000        # expert bit-time clock


class IdType(IntEnum):
    STANDARD = 0
    EXTENDED = 1


class FrameType(IntEnum):
    DATA = 1
    REMOTE = 2
    BOTH = 3


class DesFrame(IntEnum):
    """Destination frame-type handling for a remap rule."""
    REMAINS_UNCHANGED = 2        # wire 0x20 — keep the source frame type
    REMOTE = 1                   # wire 0x10 — convert to remote frame


class BaudMode(IntEnum):
    PRESET = 0                   # b0 = 0; preset/manual rate in the baud field
    EXPERT = 1                   # b0 = 1; BRP/TSEG1/TSEG2/SJW packing


# --- port record byte offsets ---------------------------------------------
PORT_MODE = 0                    # b0  BaudMode x0x10
PORT_TSEG1 = 1                   # b1  expert TSEG1 x0x10
PORT_TSEG2 = 2                   # b2  expert TSEG2 x0x10
PORT_SJW = 3                     # b3  expert SJW x0x10
PORT_BRP = 4                     # b4..5 u16 LE ns: BRP (expert only; zero in preset)
PORT_BUSOFF_MS = 10              # b10..11 u16 LE ns: Bus-Off recovery ms, BOTH modes
                                 # (live-verified 2027-01-01, #61; >15 ns proven, #3)
PORT_BAUD = 6                    # b6..9 u32 LE ns: baud in bps
# b14 routing/enable, TWO domains — do not mix them:
#   pre-shift (PortConfig.routing_raw, encode_scalar input): bit P = port P
#     enable (self bit); bit Q != P = forward to port Q.
#   wire byte = pre-shift value << 4: e.g. CAN0 enabled + forward CAN3 =
#     pre-shift 0x09 -> wire 0x90 (live-proven).
PORT_ROUTING = 14
PORT_REMOTE_FILTER = 15          # b15 drop remote frames x0x10
PORT_TERMINATION = 16            # b16 120 ohm termination x0x10

# --- expert bit-time limits ------------------------------------------------
BRP_RANGE = (1, 1024)
# Live-verified 2027-01-01 (issue #8): TSEG1=16 packs as ns_byte(16)=0x01 and
# the firmware accepts it — the full vendor GUI range is encodable.
TSEG1_RANGE = (2, 16)
TSEG2_RANGE = (1, 8)
SJW_RANGE = (1, 4)