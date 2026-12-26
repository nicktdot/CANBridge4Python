"""Transport buffering — kernel drain, remainder preservation, stale frames."""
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


def test_timeout_discards_unread_suffix_on_undrained_port():
    # Bugbot on #44: without reset_input_buffer, the unread suffix of a late
    # response stays on the port at timeout and must not prefix the next
    # transaction. The 0.005 s deadline expires during the first empty-read
    # sleep, leaving the third chunk (the suffix) unread on the port.
    class NoDrain(FakePort):
        reset_input_buffer = None

    p = NoDrain([b"<R,1000,1000,40 BC", b"", b"41 01 ;\n"])
    t = SerialTransport(p, timeout=0.005)
    with pytest.raises(TransportError, match="timeout"):
        t.read_reg(1, 1)
    p.chunks.append(b"<R,2000,1000,AB ;\n")
    assert t.read_reg(2, 1) == bytes.fromhex("ab")
