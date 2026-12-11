"""Wire codec for the CAN Bridge 4 ASCII config protocol.

Two encodings are used throughout:

* **ns (nibble-swap) integers** — multi-byte numbers (IDs, counts, baud) are
  stored little-endian with each byte's nibbles swapped. ``encode_u32`` /
  ``decode_u32`` implement this.
* **x0x10 scalars** — small scalar fields (flags, types, termination, ...) are
  stored as ``value << 4`` in a single byte.

Request/response framing is plain ASCII, ``;``-terminated, no address prefix:

    >R,<reg>,<sub>;                 read
    >W,<reg>,<sub>,<hexblob>;       write
    <R,<reg>000,<sub*1000>,<blob>;  read response (blob = space-separated hex)
    <W,<reg>000,<sub*1000>;         write ack (bare on live firmware)
"""
from __future__ import annotations

import re
from dataclasses import dataclass


def ns_byte(b: int) -> int:
    """Swap the two nibbles of a byte."""
    return ((b & 0x0F) << 4) | ((b >> 4) & 0x0F)


def encode_u32(value: int) -> bytes:
    """Encode a 32-bit integer as 4 ns bytes, little-endian."""
    if not 0 <= value <= 0xFFFFFFFF:
        raise ValueError(f"u32 out of range: {value}")
    return bytes(ns_byte(b) for b in value.to_bytes(4, "little"))


def decode_u32(data: bytes) -> int:
    """Decode 4 ns bytes (little-endian) into a 32-bit integer."""
    if len(data) != 4:
        raise ValueError(f"expected 4 bytes, got {len(data)}")
    return int.from_bytes(bytes(ns_byte(b) for b in data), "little")


def encode_scalar(value: int) -> int:
    """Encode a small scalar as a single x0x10 byte."""
    if not 0 <= value <= 0x0F:
        raise ValueError(f"scalar out of range: {value}")
    return value << 4


def decode_scalar(byte: int) -> int:
    return (byte >> 4) & 0x0F


def encode_u16_scalar(value: int) -> bytes:
    """Encode a scalar that occupies a u16 LE field (e.g. Bus-Off ms / BRP)."""
    return encode_u32(value)[:2]


def decode_u16_scalar(data: bytes) -> int:
    return decode_u32(data + b"\x00\x00")


# --- framing ---------------------------------------------------------------

def build_read(reg: int, sub: int) -> bytes:
    return f">R,{reg:x},{sub};".encode("ascii")


def build_write(reg: int, sub: int, blob: bytes) -> bytes:
    return f">W,{reg:x},{sub},{blob.hex()};".encode("ascii")


@dataclass
class Response:
    verb: str            # 'R' or 'W'
    reg: int             # request register (high nibble page decoded)
    sub: int             # request sub-block
    blob: bytes | None   # payload bytes (None for a bare write ack)
    raw: str


_READ_RE = re.compile(r"<([RW]),([0-9A-Fa-f]{4}),([0-9A-Fa-f]{4})(?:,(.*?))?;")


def parse_response(line: str) -> Response | None:
    """Parse one ``<...;`` response line. Whitespace inside the blob is ignored."""
    m = _READ_RE.search(line)
    if not m:
        return None
    verb, reg_s, sub_s, blob_s = m.groups()
    reg = int(reg_s, 16) >> 12
    sub = int(sub_s, 16) // 0x1000
    blob = None
    if blob_s is not None:
        hexstr = re.sub(r"\s+", "", blob_s)
        if hexstr:
            blob = bytes.fromhex(hexstr)
    return Response(verb=verb, reg=reg, sub=sub, blob=blob, raw=line.strip())


def split_frames(buf: bytes) -> tuple[list[str], bytes]:
    """Split a byte buffer into complete ``;``-terminated frames + remainder.

    The device wraps replies in ``\\n``; frames are delimited by ``;``.
    """
    text = buf.decode("ascii", errors="replace")
    frames: list[str] = []
    start = 0
    while True:
        idx = text.find(";", start)
        if idx < 0:
            break
        chunk = text[start:idx + 1].strip()
        if chunk:
            frames.append(chunk)
        start = idx + 1
    remainder = text[start:].encode("ascii", errors="replace")
    return frames, remainder