"""Serial transport for the CAN Bridge 4 USB-CDC config port."""
from __future__ import annotations

import math
import time

from .codec import (Response, build_read, build_write, echo_token,
                    parse_response, split_frames)
from .constants import CONFIG_BAUD


class TransportError(RuntimeError):
    pass


# Largest legitimate single response is the 28-byte diagnostic mirror
# (~84 hex chars + spacing); 8192 is generous headroom. A peer that streams
# more than this without a ';' is noise or the wrong device — fail fast.
MAX_BUF_BYTES = 8192


def _check_timeout(timeout) -> None:
    # <=0 or NaN times out instantly; inf hangs forever — reject both
    if (isinstance(timeout, bool) or not isinstance(timeout, (int, float))
            or not math.isfinite(timeout) or timeout <= 0):
        raise ValueError(f"timeout must be a finite number > 0, got {timeout!r}")


class SerialTransport:
    """Line-framed request/response over a pyserial port (or any read/write
    file-like object, which lets the offline simulator stand in for hardware).

    The device wraps replies in ``\\n`` and terminates each frame with ``;``.
    A write is acknowledged with a bare ``<W,regecho,subecho;`` on live firmware.
    Responses are validated against the expected echo tokens (see codec).
    """

    def __init__(self, port, timeout: float = 1.0):
        _check_timeout(timeout)
        self._serial = port
        self._timeout = timeout
        self._buf = b""

    @classmethod
    def open(cls, device: str, timeout: float = 1.0) -> "SerialTransport":
        # validate BEFORE opening: pyserial accepts 0/None/nan/inf, and a
        # post-open rejection would leak the handle and the exclusive lock
        _check_timeout(timeout)
        import serial  # pyserial, imported lazily so the codec works without it
        # exclusive=True: POSIX takes flock(LOCK_EX|LOCK_NB) so a second
        # exclusive opener fails fast instead of interleaving frames; the
        # win32 backend opens exclusive by default and accepts True. The
        # POSIX lock is ADVISORY — it only excludes openers that also request
        # exclusive mode (pyserial >= 3.3).
        ser = serial.Serial(device, CONFIG_BAUD, bytesize=8, parity="N",
                            stopbits=1, timeout=0.05, write_timeout=timeout,
                            exclusive=True)
        return cls(ser, timeout=timeout)

    def close(self) -> None:
        try:
            self._serial.close()
        except Exception:
            pass

    def _read_frame(self) -> str:
        deadline = time.monotonic() + self._timeout
        while time.monotonic() < deadline:
            # The retained remainder never holds a complete frame, so only
            # rescan when a ';' is present — avoids O(N²) rescans on noise.
            if b";" in self._buf:
                frames, rem = split_frames(self._buf)
                if frames:
                    # keep extra complete frames AND the incomplete remainder,
                    # in stream order, for the next transaction
                    extra = ";".join(frames[1:])
                    self._buf = ((extra + ";") if extra else "").encode() + rem
                    return frames[0]
                self._buf = rem
            chunk = self._serial.read(256)
            if chunk:
                self._buf += chunk
                if len(self._buf) > MAX_BUF_BYTES:
                    self._buf = b""
                    raise TransportError(
                        f"receive buffer exceeded {MAX_BUF_BYTES} bytes "
                        "without a complete frame")
            else:
                time.sleep(0.01)
        # Drop any partial frame so the next transaction starts clean; a
        # stale remainder could false-match an ambiguous echo token.
        self._buf = b""
        self._discard_pending()
        raise TransportError("timeout waiting for response frame")

    def _discard_pending(self) -> None:
        # On a file-like port without reset_input_buffer, unread leftovers
        # (e.g. the suffix of a late response) would otherwise prefix the
        # next transaction. Bounded by the same deadline and byte cap as
        # normal reads — a streaming peer must not turn recovery into a hang
        # (Bugbot round 2). Injected file-like ports must have bounded reads
        # (pyserial sets a 0.05 s serial timeout; simulator reads return
        # immediately); a single blocking read() cannot be preempted here.
        drain = getattr(self._serial, "reset_input_buffer", None)
        if drain:
            drain()
            return
        deadline = time.monotonic() + self._timeout
        dropped = 0
        while time.monotonic() < deadline and dropped <= MAX_BUF_BYTES:
            chunk = self._serial.read(256)
            if not chunk:
                break
            dropped += len(chunk)

    def transact(self, cmd: bytes) -> Response:
        # Drain stale kernel bytes before writing; keep the transport-level
        # buffer (it holds the ordered remainder of the previous response).
        # Echo validation rejects any frame that is not this request's answer.
        drain = getattr(self._serial, "reset_input_buffer", None)
        if drain:
            drain()
        self._serial.write(cmd)
        flush = getattr(self._serial, "flush", None)
        if flush:
            flush()
        line = self._read_frame()
        resp = parse_response(line)
        if resp is None:
            # recovery simplicity: discard any frames queued behind the
            # corrupt one rather than risk re-parsing poisoned state
            self._buf = b""
            raise TransportError(f"unparseable response: {line!r}")
        return resp

    def _check_echo(self, resp: Response, reg: int, sub: int) -> None:
        want_reg, want_sub = echo_token(reg), echo_token(sub)
        if resp.reg_echo != want_reg or resp.sub_echo != want_sub:
            raise TransportError(
                f"response echo mismatch: asked reg{reg:x}/sub{sub:x} "
                f"(echo {want_reg}/{want_sub}), got {resp.reg_echo}/{resp.sub_echo} "
                f"in {resp.raw!r}")

    def read_reg(self, reg: int, sub: int) -> bytes:
        resp = self.transact(build_read(reg, sub))
        if resp.verb != "R":
            raise TransportError(f"expected read response, got {resp.raw!r}")
        self._check_echo(resp, reg, sub)
        if resp.blob is None:
            raise TransportError(f"read response carried no blob: {resp.raw!r}")
        return resp.blob

    def write_reg(self, reg: int, sub: int, blob: bytes) -> None:
        resp = self.transact(build_write(reg, sub, blob))
        if resp.verb != "W":
            raise TransportError(f"expected write ack, got {resp.raw!r}")
        self._check_echo(resp, reg, sub)
