"""Typed config/rule models and their wire (blob) pack/unpack."""
from __future__ import annotations

from dataclasses import dataclass, field

from .codec import (decode_scalar, decode_u16_scalar, decode_u32,
                    encode_scalar, encode_u16_scalar, encode_u32)
from .constants import (BAUD_MAX, BAUD_MIN, FILTER_RULE_LEN, MIRROR_LEN,
                        PORT_BRP, PORT_BUSOFF_MS, PORT_RECORD_LEN,
                        REMAP_RULE_LEN, BaudMode, DesFrame, FrameType, IdType)


def _check_id_width(id_value: int, id_type: IdType) -> None:
    # models accept raw ints (0/1) as well as IdType members — normalize so
    # the error path never hits AttributeError on .name (Bugbot round 2)
    id_type = IdType(id_type)
    limit = 0x7FF if id_type == IdType.STANDARD else 0x1FFFFFFF
    if not 0 <= id_value <= limit:
        raise ValueError(
            f"CAN ID 0x{id_value:X} does not fit {id_type.name} "
            f"(max 0x{limit:X})")


@dataclass
class PortConfig:
    port: int                          # 0..3
    baud: int = 500000                 # bps
    baud_mode: BaudMode = BaudMode.PRESET
    enabled: bool = True
    forward_to: set[int] = field(default_factory=set)   # destination port indices
    termination: bool = True
    remote_filter: bool = False
    # Live capture 2027-01-01 (issue #61): busoff_ms lives at wire bytes 10-11
    # in BOTH modes; bytes 4-5 are BRP (expert only, zero in preset). The old
    # mode-multiplexed b4-5 model was inferred from a zero value and is
    # superseded. When switching to EXPERT, set the bit-time fields.
    busoff_ms: int = 0                 # Bus-Off recovery limit (ms), both modes
    # expert bit-time (used when baud_mode == EXPERT)
    brp: int = 9
    tseg1: int = 13
    tseg2: int = 2
    sjw: int = 1

    def routing_raw(self) -> int:
        raw = (1 << self.port) if self.enabled else 0
        for q in self.forward_to:
            raw |= 1 << q
        return raw

    def pack(self) -> bytes:
        self.validate()
        b = bytearray(PORT_RECORD_LEN)
        b[0] = encode_scalar(int(self.baud_mode))
        if self.baud_mode == BaudMode.EXPERT:
            b[1] = encode_scalar(self.tseg1)
            b[2] = encode_scalar(self.tseg2)
            b[3] = encode_scalar(self.sjw)
            b[PORT_BRP:PORT_BRP + 2] = encode_u16_scalar(self.brp)
        # preset: b1..5 stay zero (the vendor GUI zeroes them on Apply)
        b[6:10] = encode_u32(self.baud)
        b[PORT_BUSOFF_MS:PORT_BUSOFF_MS + 2] = encode_u16_scalar(self.busoff_ms)
        b[14] = encode_scalar(self.routing_raw())
        b[15] = encode_scalar(int(self.remote_filter))
        b[16] = encode_scalar(int(self.termination))
        return bytes(b)

    @classmethod
    def unpack(cls, port: int, blob: bytes) -> "PortConfig":
        if len(blob) < PORT_RECORD_LEN:
            raise ValueError(f"port record too short: {len(blob)}")
        mode = BaudMode(decode_scalar(blob[0]))
        routing = decode_scalar(blob[14])
        forward = {q for q in range(4) if q != port and routing & (1 << q)}
        # expert bit-time fields are undefined on the wire in preset mode
        # (b1..5 zero) — return the dataclass defaults there, not zeros
        d = cls(port=port)
        expert = mode == BaudMode.EXPERT
        return cls(
            port=port,
            baud=decode_u32(blob[6:10]),
            baud_mode=mode,
            enabled=bool(routing & (1 << port)),
            forward_to=forward,
            termination=bool(decode_scalar(blob[16])),
            remote_filter=bool(decode_scalar(blob[15])),
            busoff_ms=decode_u16_scalar(blob[PORT_BUSOFF_MS:PORT_BUSOFF_MS + 2]),
            brp=decode_u16_scalar(blob[PORT_BRP:PORT_BRP + 2]) if expert else d.brp,
            tseg1=decode_scalar(blob[1]) if expert else d.tseg1,
            tseg2=decode_scalar(blob[2]) if expert else d.tseg2,
            sjw=decode_scalar(blob[3]) if expert else d.sjw,
        )

    def validate(self) -> None:
        BaudMode(self.baud_mode)   # reject unknown mode values (raw ints too)
        if not BAUD_MIN <= self.baud <= BAUD_MAX:
            raise ValueError(f"baud {self.baud} outside {BAUD_MIN}..{BAUD_MAX}")
        if not 0 <= self.port <= 3:
            raise ValueError("port must be 0..3")
        # busoff_ms is a real stored field at b10-11 in BOTH modes (issue #61)
        if not 0 <= self.busoff_ms <= 0xFFFF:
            raise ValueError(f"busoff_ms {self.busoff_ms} outside 0..0xFFFF")
        for q in self.forward_to:
            if not 0 <= q <= 3:
                raise ValueError(f"forward_to port {q} outside 0..3")
            if q == self.port:
                raise ValueError(
                    "forward_to must not contain the port itself (self is the "
                    "enable bit, not a forward destination)")
        if self.baud_mode == BaudMode.EXPERT:
            from .constants import BRP_RANGE, SJW_RANGE, TSEG1_RANGE, TSEG2_RANGE
            for name, val, (lo, hi) in (
                ("brp", self.brp, BRP_RANGE), ("tseg1", self.tseg1, TSEG1_RANGE),
                ("tseg2", self.tseg2, TSEG2_RANGE), ("sjw", self.sjw, SJW_RANGE)):
                if not lo <= val <= hi:
                    raise ValueError(f"{name}={val} outside {lo}..{hi}")


@dataclass
class FilterRule:
    valid: bool = True
    id_type: IdType = IdType.EXTENDED
    frame_type: FrameType = FrameType.DATA
    id: int = 0
    pass_count: int = 1

    def validate(self) -> None:
        _check_id_width(self.id, self.id_type)
        FrameType(self.frame_type)   # reject raw ints outside the enum
        if not 0 <= self.pass_count <= 15:
            raise ValueError(
                f"pass_count {self.pass_count} outside 0..15 (byte 7 is an "
                "ns scalar; wider encodings are unverified)")
        # pass_count IS the ID span (live-verified 2027-01-01, issues #9/#28:
        # GUI start/end 0x321..0x325 wrote byte7=5). The consecutive-ID range
        # must fit the ID width — the vendor GUI derives the count from an
        # end ID within the width, so overflow is never a legitimate config.
        limit = 0x7FF if IdType(self.id_type) == IdType.STANDARD else 0x1FFFFFFF
        if self.id + self.pass_count - 1 > limit:
            raise ValueError("filter ID span exceeds the ID width")

    def pack(self) -> bytes:
        self.validate()
        b = bytearray(FILTER_RULE_LEN)
        b[0] = encode_scalar(int(self.valid))
        b[1] = encode_scalar(int(self.id_type))
        b[2] = encode_scalar(int(self.frame_type))
        b[3:7] = encode_u32(self.id)
        b[7] = encode_scalar(self.pass_count)
        return bytes(b)

    @classmethod
    def unpack(cls, blob: bytes) -> "FilterRule":
        if len(blob) < FILTER_RULE_LEN:
            raise ValueError(f"filter rule too short: {len(blob)}")
        # truly empty slot: all-zero (cleared) or all-0xFF (never written)
        if not any(blob) or all(b == 0xFF for b in blob):
            return cls(valid=False)
        try:
            return cls(
                valid=bool(decode_scalar(blob[0])),
                id_type=IdType(decode_scalar(blob[1])),
                frame_type=FrameType(decode_scalar(blob[2])),
                id=decode_u32(blob[3:7]),
                pass_count=decode_scalar(blob[7]),
            )
        except ValueError:
            # a DISABLED rule (valid nibble 0) can still carry stored fields:
            # preserve them when decodable (above), never crash on the slot
            if decode_scalar(blob[0]) == 0:
                return cls(valid=False)
            raise


@dataclass
class RemapRule:
    valid: bool = True
    src_id_type: IdType = IdType.EXTENDED
    # 0 = the vendor remap page's default (live-captured 2027-01-01: the
    # page has no frame selector and writes b2=0x00); semantics unconfirmed,
    # preserved as-is. Nonzero values must be valid FrameType members.
    src_frame: int = 0
    des_id_type: IdType = IdType.EXTENDED
    des_frame: DesFrame = DesFrame.REMAINS_UNCHANGED
    src_id: int = 0
    des_id: int = 0
    count: int = 1
    # 0-based source port; wire = (src_port+1) x0x10. -1 = "unset/any"
    # (wire 0x00, a documented stored state) — readable but not writable.
    src_port: int = 0

    def validate(self) -> None:
        _check_id_width(self.src_id, self.src_id_type)
        _check_id_width(self.des_id, self.des_id_type)
        if self.src_frame != 0:      # 0 = vendor remap-page default (captured)
            FrameType(self.src_frame)
        DesFrame(self.des_frame)
        if not 0 <= self.src_port <= 3:
            raise ValueError(f"src_port {self.src_port} outside 0..3")
        if self.count < 1:
            raise ValueError(f"count must be >= 1, got {self.count}")
        # the range is [start, start+count-1]; the vendor GUI derives count
        # from an end ID within the ID width, so an overflowing range is not
        # a legitimate config — reject it client-side
        src_limit = 0x7FF if IdType(self.src_id_type) == IdType.STANDARD else 0x1FFFFFFF
        des_limit = 0x7FF if IdType(self.des_id_type) == IdType.STANDARD else 0x1FFFFFFF
        if self.src_id + self.count - 1 > src_limit:
            raise ValueError("source remap range exceeds the ID width")
        if self.des_id + self.count - 1 > des_limit:
            raise ValueError("destination remap range exceeds the ID width")

    def pack(self) -> bytes:
        self.validate()
        b = bytearray(REMAP_RULE_LEN)
        b[0] = encode_scalar(int(self.valid))
        b[1] = encode_scalar(int(self.src_id_type))
        b[2] = encode_scalar(int(self.src_frame))
        b[3] = encode_scalar(int(self.des_id_type))
        b[4] = encode_scalar(int(self.des_frame))
        b[5:9] = encode_u32(self.src_id)
        b[9:13] = encode_u32(self.des_id)
        b[13:17] = encode_u32(self.count)
        b[17] = encode_scalar(self.src_port + 1)
        return bytes(b)

    @classmethod
    def unpack(cls, blob: bytes) -> "RemapRule":
        if len(blob) < REMAP_RULE_LEN:
            raise ValueError(f"remap rule too short: {len(blob)}")
        # truly empty slot: all-zero (cleared) or all-0xFF (never written)
        if not any(blob) or all(b == 0xFF for b in blob):
            return cls(valid=False)
        try:
            raw_port = decode_scalar(blob[17])
            if raw_port > 4:
                raise ValueError(
                    f"remap src_port wire byte 0x{blob[17]:02X} outside "
                    "0x00..0x40")
            sf = decode_scalar(blob[2])
            return cls(
                valid=bool(decode_scalar(blob[0])),
                src_id_type=IdType(decode_scalar(blob[1])),
                src_frame=FrameType(sf) if sf else 0,   # 0 = vendor default
                des_id_type=IdType(decode_scalar(blob[3])),
                des_frame=DesFrame(decode_scalar(blob[4])),
                src_id=decode_u32(blob[5:9]),
                des_id=decode_u32(blob[9:13]),
                count=decode_u32(blob[13:17]),
                # wire 0x00 -> -1 sentinel ("unset/any"), a real stored state
                src_port=raw_port - 1,
            )
        except ValueError:
            # a DISABLED rule (valid nibble 0) can still carry stored fields:
            # preserve them when decodable (above), never crash on the slot
            if decode_scalar(blob[0]) == 0:
                return cls(valid=False)
            raise


@dataclass
class Diagnostics:
    """Per-port diagnostic mirror (reg3). Partially decoded — see protocol.md."""
    port: int
    raw: bytes
    baud: int = 0
    error_b8: int = 0
    error_b9: int = 0
    error_b10: int = 0
    status_b0: int = 0
    status_b2: int = 0
    status_b3: int = 0
    packets_a: int = 0               # b20..21 u16 LE
    packets_b: int = 0               # b24..25 u16 LE

    @classmethod
    def unpack(cls, port: int, blob: bytes) -> "Diagnostics":
        # a truncated read must not report affirmative zero counters —
        # consistent with the other models' short-blob refusal. Live mirror
        # reads return exactly MIRROR_LEN bytes; longer blobs use the prefix.
        if len(blob) < MIRROR_LEN:
            raise ValueError(f"diagnostic mirror too short: {len(blob)}")
        b = blob.ljust(MIRROR_LEN, b"\x00")
        return cls(
            port=port, raw=bytes(blob),
            baud=decode_u32(b[4:8]),
            error_b8=b[8], error_b9=b[9], error_b10=b[10],
            status_b0=b[0], status_b2=b[2], status_b3=b[3],
            packets_a=int.from_bytes(b[20:22], "little"),
            packets_b=int.from_bytes(b[24:26], "little"),
        )