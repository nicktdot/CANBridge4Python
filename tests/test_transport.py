"""Transport buffering — kernel drain, remainder preservation, stale frames."""
import os

import pytest

from canbridge4.codec import build_read
from canbridge4.transport import SerialTransport, TransportError


class FakePort:
    """File-like port with scripted read chunks and a drainable kernel buffer."""

    def __init__(self, chunks):
        self.chunks = list(chunks)
        self.kern = b""
        self.written = []
        self.events = []

    def reset_input_buffer(self):
        self.events.append("drain")
        self.kern = b""

    def write(self, data):
        self.events.append("write")
        self.written.append(data)

    def flush(self):
        pass

    def read(self, n=256):
        if self.kern:
            out, self.kern = self.kern[:n], self.kern[n:]
            return out
        if self.chunks:
            return self.chunks.pop(0)
        return b""

    def close(self):
        pass


def test_drain_happens_before_write():
    p = FakePort([b"<R,1000,1000,40 BC 41 01 ;\n"])
    t = SerialTransport(p, timeout=0.5)
    t.read_reg(1, 1)
    assert p.events == ["drain", "write"]


def test_stale_kernel_bytes_are_drained():
    p = FakePort([b"<R,1000,1000,40 BC 41 01 ;\n"])
    p.kern = b"<R,3000,1000,DE AD ;\n"   # stale answer from another register
    t = SerialTransport(p, timeout=0.5)
    assert t.read_reg(1, 1) == bytes.fromhex("40bc4101")


def test_incomplete_remainder_survives_across_transacts():
    p = FakePort([b"<R,1000,1000,40 BC 41 01 ;\n<R,20",
                  b"00,1000,00 00 ;\n"])
    t = SerialTransport(p, timeout=0.5)
    assert t.read_reg(1, 1) == bytes.fromhex("40bc4101")
    assert t.read_reg(2, 1) == bytes.fromhex("0000")


def test_extra_complete_frames_stay_buffered_in_order():
    p = FakePort([b"<R,1000,1000,40 BC 41 01 ;\n<R,2000,1000,AB ;\n"])
    t = SerialTransport(p, timeout=0.5)
    assert t.read_reg(1, 1) == bytes.fromhex("40bc4101")
    assert t.read_reg(2, 1) == bytes.fromhex("ab")
    assert len(p.written) == 2          # second answer came from the buffer


def test_stale_buffered_frame_rejected_by_echo():
    p = FakePort([b"<R,3000,1000,DE AD ;\n<R,1000,1000,40 BC 41 01 ;\n"])
    t = SerialTransport(p, timeout=0.5)
    with pytest.raises(TransportError):
        t.read_reg(1, 1)                # first frame is reg3's answer, not reg1


def test_filelike_without_drain_still_works():
    class NoDrain(FakePort):
        reset_input_buffer = None

    p = NoDrain([b"<R,1000,1000,40 BC 41 01 ;\n"])
    t = SerialTransport(p, timeout=0.5)
    assert t.read_reg(1, 1) == bytes.fromhex("40bc4101")


def test_malformed_hex_payload_raises_transport_error():
    # issue #35: a corrupted blob must surface as TransportError, not ValueError
    p = FakePort([b"<R,1000,1000,ZZ ;\n"])
    t = SerialTransport(p, timeout=0.5)
    with pytest.raises(TransportError):
        t.read_reg(1, 1)


def test_oversized_stream_without_semicolon_fails_fast():
    # issue #34: unbounded growth on a noisy/wrong peer is capped
    from canbridge4.transport import MAX_BUF_BYTES
    noise = b"X" * 256
    p = FakePort([noise] * (MAX_BUF_BYTES // 256 + 2))
    t = SerialTransport(p, timeout=0.5)
    with pytest.raises(TransportError, match="buffer exceeded"):
        t.read_reg(1, 1)
    assert t._buf == b""


def test_timeout_clears_partial_frame_and_recovers():
    # issue #34: a partial frame left by a timeout must not poison the next
    # transaction (ambiguous echo tokens make stale data dangerous)
    p = FakePort([b"<R,1000,1000,40 BC"])
    t = SerialTransport(p, timeout=0.05)
    with pytest.raises(TransportError, match="timeout"):
        t.read_reg(1, 1)
    assert t._buf == b""
    p.chunks.append(b"<R,1000,1000,40 BC 41 01 ;\n")
    assert t.read_reg(1, 1) == bytes.fromhex("40bc4101")


def test_unparseable_frame_clears_buffer():
    p = FakePort([b"<R,1000,1000,ZZ ;\n<R,2000,1000,AB ;\n"])
    t = SerialTransport(p, timeout=0.5)
    with pytest.raises(TransportError, match="unparseable"):
        t.read_reg(1, 1)
    assert t._buf == b""


def test_timeout_discards_unread_suffix_on_undrained_port(monkeypatch):
    # Bugbot on #44: without reset_input_buffer, the unread suffix of a late
    # response stays on the port at timeout and must not prefix the next
    # transaction. Deterministic: a fake clock advances 10 ms per read, so
    # the 15 ms deadline expires after the empty read with the suffix still
    # queued — no dependence on real scheduling (Bugbot round 2).
    from canbridge4 import transport as transport_mod
    clock = {"t": 0.0}
    monkeypatch.setattr(transport_mod.time, "monotonic", lambda: clock["t"])

    class NoDrain(FakePort):
        reset_input_buffer = None

        def read(self, n=256):
            clock["t"] += 0.01
            return super().read(n)

    p = NoDrain([b"<R,1000,1000,40 BC", b"", b"41 01 ;\n"])
    t = SerialTransport(p, timeout=0.015)
    with pytest.raises(TransportError, match="timeout"):
        t.read_reg(1, 1)
    p.chunks.append(b"<R,2000,1000,AB ;\n")
    assert t.read_reg(2, 1) == bytes.fromhex("ab")


def test_discard_bounded_on_streaming_peer(monkeypatch):
    # Bugbot round 2 on #44: a peer that keeps supplying data must not turn
    # timeout recovery into an infinite read loop — the discard is bounded
    # by the deadline and MAX_BUF_BYTES.
    from canbridge4 import transport as transport_mod
    clock = {"t": 0.0}
    monkeypatch.setattr(transport_mod.time, "monotonic", lambda: clock["t"])

    class StreamPort(FakePort):
        reset_input_buffer = None

        def read(self, n=256):
            clock["t"] += 0.01
            return b"X" * 256

    t = SerialTransport(StreamPort([]), timeout=0.015)
    with pytest.raises(TransportError, match="timeout"):
        t.read_reg(1, 1)


@pytest.mark.parametrize("bad", [0, -1, float("nan"), float("inf"), True, "1"])
def test_invalid_timeout_refused(bad):
    # issue #40: <=0/NaN time out instantly, inf hangs — reject at construction
    with pytest.raises(ValueError):
        SerialTransport(FakePort([]), timeout=bad)


@pytest.mark.parametrize("bad", [0, float("nan"), float("inf")])
def test_open_rejects_bad_timeout_before_opening_port(bad, monkeypatch):
    # Bugbot on #46: a post-open rejection would leak the handle + lock
    import serial
    opened = []

    class FakeSerial:
        def __init__(self, *a, **kw):
            opened.append(a)

    monkeypatch.setattr(serial, "Serial", FakeSerial)
    with pytest.raises(ValueError):
        SerialTransport.open("/dev/null", timeout=bad)
    assert opened == []


def test_open_requests_exclusive_access(monkeypatch):
    # issue #36: the pyserial open must request exclusive mode
    import serial
    seen = {}

    class FakeSerial:
        def __init__(self, *a, **kw):
            seen.update(kw)

        def close(self):
            pass

    monkeypatch.setattr(serial, "Serial", FakeSerial)
    SerialTransport.open("/dev/null", timeout=1.0)
    assert seen.get("exclusive") is True


@pytest.mark.skipif(os.name != "posix", reason="flock is POSIX-only")
def test_second_exclusive_open_fails_fast():
    # issue #36: on POSIX a second exclusive opener must raise, not interleave
    import serial
    master, slave = os.openpty()
    try:
        path = os.ttyname(slave)
        t1 = SerialTransport.open(path, timeout=0.2)
        try:
            with pytest.raises(serial.SerialException):
                SerialTransport.open(path, timeout=0.2)
        finally:
            t1.close()
    finally:
        os.close(master)
        os.close(slave)
