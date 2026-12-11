"""Serial transport for the CAN Bridge 4 USB-CDC config port."""
from __future__ import annotations

import time

from .codec import Response, build_read, build_write, parse_response, split_frames
from .constants import CONFIG_BAUD


class TransportError(RuntimeError):
    pass


class SerialTransport:
    """Line-framed request/response over a pyserial port (or any read/write
    file-like object, which lets the offline simulator stand in for hardware).

    The device wraps replies in ``\\n`` and terminates each frame with ``;``.
    A write is acknowledged with a bare ``<W,reg000,sub*1000;`` on live firmware.
    """

    def __init__(self, port, timeout: float = 1.0):
        self._serial = port
        self._timeout = timeout
        self._buf = b""

    @classmethod
    def open(cls, device: str, timeout: float = 1.0) -> "SerialTransport":
        import serial  # pyserial, imported lazily so the codec works without it
        ser = serial.Serial(device, CONFIG_BAUD, bytesize=8, parity="N",
                            stopbits=1, timeout=0.05, write_timeout=timeout)
        return cls(ser, timeout=timeout)

    def close(self) -> None:
        try:
            self._serial.close()
        except Exception:
            pass

    def _read_frame(self) -> str:
        deadline = time.monotonic() + self._timeout
        while time.monotonic() < deadline:
            frames, self._buf = split_frames(self._buf)
            if frames:
                # return the first frame; keep any extra frames buffered
                extra = ";".join(frames[1:])
                self._buf = (extra + ";").encode() if extra else self._buf
                return frames[0]
            chunk = self._serial.read(256)
            if chunk:
                self._buf += chunk
            else:
                time.sleep(0.01)
        raise TransportError("timeout waiting for response frame")

    def transact(self, cmd: bytes) -> Response:
        self._buf = b""
        self._serial.write(cmd)
        flush = getattr(self._serial, "flush", None)
        if flush:
            flush()
        line = self._read_frame()
        resp = parse_response(line)
        if resp is None:
            raise TransportError(f"unparseable response: {line!r}")
        return resp

    def read_reg(self, reg: int, sub: int) -> bytes:
        resp = self.transact(build_read(reg, sub))
        if resp.verb != "R":
            raise TransportError(f"expected read response, got {resp.raw!r}")
        if resp.blob is None:
            raise TransportError(f"read response carried no blob: {resp.raw!r}")
        return resp.blob

    def write_reg(self, reg: int, sub: int, blob: bytes) -> None:
        resp = self.transact(build_write(reg, sub, blob))
        if resp.verb != "W":
            raise TransportError(f"expected write ack, got {resp.raw!r}")
        if resp.reg != reg or resp.sub != sub:
            raise TransportError(
                f"write ack mismatch: asked reg{reg:x}/sub{sub}, "
                f"got reg{resp.reg:x}/sub{resp.sub}")