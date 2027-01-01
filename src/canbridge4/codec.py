"""Wire codec for the CAN Bridge 4 ASCII config protocol.

Two encodings are used throughout:

* **ns (nibble-swap) integers** — multi-byte numbers (IDs, counts, baud) are
  stored little-endian with each byte's nibbles swapped. ``encode_u32`` /
  ``decode_u32`` implement this.
* **ns scalars** — small scalar fields (flags, types, termination, TSEG1, ...)
  are stored as a single nibble-swapped byte (``ns_byte(value)``). Identical to
  ``value << 4`` for 0..15; live capture 2027-01-01 proved TSEG1=16 packs as
  ``0x01`` (issue #8), so the swap — not the shift — is the true encoding.

Request/response framing is plain ASCII, ``;``-terminated, no address prefix:

    >R,<reg>,<sub>;                 read (reg and sub are HEX on the wire)
    >W,<reg>,<sub>,<hexblob>;       write
    <R,<regecho>,<subecho>,<blob>;  read response (blob = space-separated hex)
    <W,<regecho>,<subecho>;         write ack (bare on live firmware)

Echo rule (live-captured, 400 request/response pairs): the device echoes the
request's reg/sub token **uppercased and right-padded with '0' to four
characters** — it is NOT an arithmetic ``value << 12``. ``1`` echoes ``1000``,
``01`` echoes ``0100``, ``a1`` echoes ``A100``, ``81`` echoes ``8100``. The
echo is therefore ambiguous (``1`` and ``10`` both echo ``1000``) and must be
validated by comparing against ``echo_token()`` of the request, never by
decoding it back to a number.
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
    """Encode a small scalar as a nibble-swapped byte (self-inverse).

    Live-verified 2027-01-01 (issue #8): TSEG1=16 -> 0x01. For 0..15 this
    equals value<<4, so all earlier captures are unchanged.
    """
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 0xFF:
        raise ValueError(f"scalar out of range: {value!r}")
    return ns_byte(value)


def decode_scalar(byte: int) -> int:
    return ns_byte(byte)


def encode_u16_scalar(value: int) -> bytes:
    """Encode a scalar in a u16 LE nibble-swapped field (Bus-Off ms / BRP).

    LIVE-VERIFIED 2027-01-01 (issues #3/#27): the vendor client wrote
    Bus-Off 100 ms as ``46 00`` and expert BRP 18 as ``21 00`` — exactly
    this encoding (nibble-swap per byte + reverse, u32 truncated to 2).
    The plain-x0x10 alternative (``40 06`` / ``20 01``) is disproven.
    Agrees with x0x10 for 0..15, which is why earlier captures were
    ambiguous.
    """
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 0xFFFF:
        raise ValueError(f"u16 scalar out of range: {value!r}")
    return encode_u32(value)[:2]


def decode_u16_scalar(data: bytes) -> int:
    """Decode a u16 LE nibble-swapped scalar (see encode_u16_scalar caveat)."""
    return decode_u32(data + b"\x00\x00")


# --- framing ---------------------------------------------------------------

def echo_token(value: int) -> str:
    """The device's reg/sub echo: hex token, uppercased, right-padded to 4."""
    return f"{value:x}".upper().ljust(4, "0")[:4]


def _check_reg_sub(reg: int, sub: int) -> None:
    # the wire tokens are hex, right-padded to 4 chars by the device echo;
    # out-of-range values would emit malformed frames or truncated echoes
    for name, v in (("reg", reg), ("sub", sub)):
        if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 0xFFFF:
            raise ValueError(f"{name} must be an int in 0..0xFFFF, got {v!r}")


def build_read(reg: int, sub: int) -> bytes:
    _check_reg_sub(reg, sub)
    return f">R,{reg:x},{sub:x};".encode("ascii")


def build_write(reg: int, sub: int, blob: bytes) -> bytes:
    _check_reg_sub(reg, sub)
    return f">W,{reg:x},{sub:x},{blob.hex()};".encode("ascii")


@dataclass
class Response:
    verb: str            # 'R' or 'W'
    reg: int             # legacy arithmetic decode — UNRELIABLE for reg > 0xF
    sub: int             # legacy arithmetic decode — UNRELIABLE for 2-digit subs
    blob: bytes | None   # payload bytes (None for a bare write ack)
    raw: str
    reg_echo: str = ""   # echo exactly as sent (uppercased) — validate with this
    sub_echo: str = ""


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
            try:
                blob = bytes.fromhex(hexstr)
            except ValueError:
                # serial noise / bit flip / malformed reply: treat as an
                # unparseable frame so transact() raises TransportError
                # instead of leaking ValueError past callers' error handling
                return None
    return Response(verb=verb, reg=reg, sub=sub, blob=blob, raw=line.strip(),
                    reg_echo=reg_s.upper(), sub_echo=sub_s.upper())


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
