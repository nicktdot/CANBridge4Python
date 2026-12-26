"""End-to-end device API tests against the offline simulator."""
import pytest

from canbridge4 import (CANBridge4, DesFrame, DeviceError, FilterRule,
                        FrameType, IdType, PortConfig, RemapRule)
from canbridge4.transport import SerialTransport
from simulator import SimCANBridge4


def make_bridge():
    sim = SimCANBridge4()
    br = CANBridge4(SerialTransport(sim, timeout=0.5))
    br.connect()
    return br, sim


def test_connect_identity():
    br, _ = make_bridge()
    assert br.device_id == 0xCB04


def test_connect_rejects_wrong_id():
    sim = SimCANBridge4()
    sim.regs[(0x1, 1)] = bytes.fromhex("00000000")  # id word 0x0000, not CB04
    br = CANBridge4(SerialTransport(sim, timeout=0.5))
    with pytest.raises(DeviceError):
        br.connect()


def test_rejected_identity_leaves_attrs_none():
    # issue #37: connect() must not mutate self before the identity check
    sim = SimCANBridge4()
    sim.regs[(0x1, 1)] = bytes.fromhex("00000000")
    br = CANBridge4(SerialTransport(sim, timeout=0.5))
    with pytest.raises(DeviceError):
        br.connect()
    assert br.device_id is None and br.version is None


def test_open_closes_transport_on_failed_handshake(monkeypatch):
    # issue #37: a leaked COM handle blocks immediate retries on Windows
    from canbridge4 import device as device_mod
    sim = SimCANBridge4()
    sim.regs[(0x1, 1)] = bytes.fromhex("00000000")
    t = SerialTransport(sim, timeout=0.5)
    closed = []
    orig_close = t.close

    def tracking_close():
        closed.append(True)
        orig_close()

    t.close = tracking_close
    monkeypatch.setattr(device_mod.SerialTransport, "open",
                        classmethod(lambda cls, device, timeout=1.0: t))
    with pytest.raises(DeviceError):
        CANBridge4.open("/dev/null")
    assert closed == [True]


def test_port_roundtrip():
    br, _ = make_bridge()
    cfg = br.read_port(0)
    assert cfg.baud == 500000
    cfg.baud = 250000
    cfg.forward_to = {1, 2}
    cfg.remote_filter = True
    br.write_port(cfg)
    back = br.read_port(0)
    assert back.baud == 250000
    assert back.forward_to == {1, 2}
    assert back.remote_filter is True


def test_port_routing_encoding():
    cfg = PortConfig(port=0, enabled=True, forward_to={1, 2})
    assert cfg.pack()[14] == 0x70
    assert PortConfig(port=3, enabled=False).pack()[14] == 0x00
    assert PortConfig(port=3, enabled=True).pack()[14] == 0x80
    # live-proven commissioned pair: CAN0 <-> CAN3
    assert PortConfig(port=0, enabled=True, forward_to={3}).pack()[14] == 0x90
    assert PortConfig(port=3, enabled=True, forward_to={0}).pack()[14] == 0x90
    assert PortConfig(port=0, enabled=True, forward_to={3}).routing_raw() == 0x09


def test_filter_roundtrip():
    br, _ = make_bridge()
    rule = FilterRule(id_type=IdType.EXTENDED, frame_type=FrameType.DATA,
                      id=0xA101, pass_count=1)
    br.write_filter(0, 0, rule)
    back = br.read_filter(0, 0)
    assert back.id == 0xA101 and back.valid and back.pass_count == 1


def test_remap_roundtrip():
    br, _ = make_bridge()
    rule = RemapRule(src_id=0xA101, des_id=0xB202, count=1, src_port=1,
                     des_frame=DesFrame.REMAINS_UNCHANGED)
    br.write_remap(0, 0, rule)
    back = br.read_remap(0, 0)
    assert back.src_id == 0xA101 and back.des_id == 0xB202
    assert back.count == 1 and back.src_port == 1
    assert back.des_frame == DesFrame.REMAINS_UNCHANGED


def test_remap_count_is_u32():
    # the operator's end-ID typo proved the count is a full u32 (618256)
    rule = RemapRule(src_id=0xA101, des_id=0xB202, count=618256, src_port=1)
    blob = rule.pack()
    assert blob[13:17].hex() == "01f69000"
    assert RemapRule.unpack(blob).count == 618256


@pytest.mark.parametrize("idx", [0, 9, 15, 99])
def test_filter_roundtrip_high_indices(idx):
    # issue #1: sub-index is hex on the wire; decimal formatting corrupted >=9
    br, sim = make_bridge()
    rule = FilterRule(id_type=IdType.EXTENDED, frame_type=FrameType.DATA,
                      id=0xA101 + idx, pass_count=1)
    br.write_filter(0, idx, rule)
    assert (0x4, idx + 1) in sim.regs
    back = br.read_filter(0, idx)
    assert back.id == 0xA101 + idx and back.valid


@pytest.mark.parametrize("idx", [0, 9, 15, 99])
def test_remap_roundtrip_high_indices(idx):
    br, sim = make_bridge()
    rule = RemapRule(src_id=0xA101, des_id=0xB202 + idx, count=1, src_port=1)
    br.write_remap(0, idx, rule)
    assert (0x5, idx + 1) in sim.regs
    back = br.read_remap(0, idx)
    assert back.des_id == 0xB202 + idx and back.count == 1


def test_read_filters_empty_slots():
    # issue #2: fresh simulator slots are all-zero; unpack must not cast enums
    br, _ = make_bridge()
    rules = br.read_filters(0)
    assert len(rules) == 100 and all(not r.valid for r in rules)


def test_read_remaps_empty_slots():
    br, _ = make_bridge()
    rules = br.read_remaps(0)
    assert len(rules) == 100 and all(not r.valid for r in rules)


def test_cleared_slot_rereads_as_empty():
    br, _ = make_bridge()
    br.write_filter(0, 0, FilterRule(id=0xA101))
    br.clear_filter(0, 0)
    assert br.read_filter(0, 0).valid is False
    br.write_remap(0, 0, RemapRule(src_id=0xA101, des_id=0xB202, src_port=1))
    br.clear_remap(0, 0)
    assert br.read_remap(0, 0).valid is False


def test_disabled_rule_keeps_stored_fields():
    # Bugbot round 2: valid=False with meaningful fields must round-trip,
    # not collapse to defaults
    f = FilterRule(valid=False, id_type=IdType.EXTENDED,
                   frame_type=FrameType.DATA, id=0xA101, pass_count=3)
    back = FilterRule.unpack(f.pack())
    assert back.valid is False and back.id == 0xA101 and back.pass_count == 3
    r = RemapRule(valid=False, src_id=0xA101, des_id=0xB202, count=5,
                  src_port=1)
    back = RemapRule.unpack(r.pack())
    assert back.valid is False and back.src_id == 0xA101
    assert back.des_id == 0xB202 and back.count == 5 and back.src_port == 1


def test_disabled_slot_with_undecodable_fields_does_not_crash():
    blob = bytearray(11)
    blob[0] = 0x00          # valid nibble 0 (disabled)
    blob[2] = 0x00          # FrameType(0) would raise
    blob[3:7] = b"\x10\x1a\x00\x00"
    back = FilterRule.unpack(bytes(blob))
    assert back.valid is False


def test_never_written_ff_slot_reads_as_empty():
    br, sim = make_bridge()
    sim.regs[(0x4, 1)] = bytes([0xFF]) * 11
    sim.regs[(0x5, 1)] = bytes([0xFF]) * 18
    assert br.read_filter(0, 0).valid is False
    assert br.read_remap(0, 0).valid is False


def test_clear_filter_verified_success_and_ff_slot():
    # issue #38: cleared (all-zero) and never-written (all-0xFF) slots both
    # read valid=False — verification must accept both
    br, sim = make_bridge()
    br.write_filter(0, 0, FilterRule(id=0xA101))
    br.clear_filter(0, 0)                      # zero read-back
    sim.regs[(0x4, 2)] = bytes([0xFF]) * 11
    br.clear_filter(0, 1)                      # 0xFF read-back


def _ack_but_ignore_writes(sim, key):
    """Device ACKs the write but the slot keeps its old value (failed clear)."""
    saved = sim.regs[key]
    orig_write = sim.write

    def write_then_restore(data):
        orig_write(data)
        sim.regs[key] = saved

    sim.write = write_then_restore


def test_clear_filter_failure_raises():
    br, sim = make_bridge()
    br.write_filter(0, 0, FilterRule(id=0xA101))
    _ack_but_ignore_writes(sim, (0x4, 1))
    with pytest.raises(DeviceError, match="not empty after clear"):
        br.clear_filter(0, 0)


def test_clear_retained_disabled_record_raises():
    # Bugbot on #38: a DISABLED record unpacks valid=False but is not an
    # empty slot — a clear that leaves it in place did not land
    br, sim = make_bridge()
    disabled = FilterRule(valid=False, id=0xA101, pass_count=3).pack()
    sim.regs[(0x4, 1)] = disabled
    _ack_but_ignore_writes(sim, (0x4, 1))
    with pytest.raises(DeviceError, match="not empty after clear"):
        br.clear_filter(0, 0)
    disabled_r = RemapRule(valid=False, src_id=0xA101, des_id=0xB202,
                           src_port=1).pack()
    sim.regs[(0x5, 1)] = disabled_r
    _ack_but_ignore_writes(sim, (0x5, 1))
    with pytest.raises(DeviceError, match="not empty after clear"):
        br.clear_remap(0, 0)


def test_clear_remap_failure_raises_and_verify_false_skips():
    br, sim = make_bridge()
    br.write_remap(0, 0, RemapRule(src_id=0xA101, des_id=0xB202, src_port=1))
    reads = []
    orig_read = br.read_remap

    def counting_read(port, idx):
        reads.append((port, idx))
        return orig_read(port, idx)

    br.read_remap = counting_read
    _ack_but_ignore_writes(sim, (0x5, 1))  # capture the valid rule first
    br.clear_remap(0, 0, verify=False)
    assert reads == []                     # no read-back when verify=False
    with pytest.raises(DeviceError, match="not empty after clear"):
        br.clear_remap(0, 0)


def test_can3_remap_writes_refused_until_capture():
    # issue #25: reg 0xB write map unverified (shared with export aggregate)
    br, sim = make_bridge()
    rule = RemapRule(src_id=0xA101, des_id=0xB202, src_port=1)
    with pytest.raises(DeviceError, match="unverified"):
        br.write_remap(3, 0, rule)
    with pytest.raises(DeviceError, match="unverified"):
        br.clear_remap(3, 0)
    assert sim.writes == []
    # reads stay available (non-destructive, live-shape-proven)
    assert br.read_remap(3, 0).valid is False
    # other ports unaffected
    br.write_remap(2, 0, rule)
    assert br.read_remap(2, 0).src_id == 0xA101


def test_diagnostics_read_and_clear():
    br, sim = make_bridge()
    d = br.read_diagnostics(3)
    assert d.port == 3
    br.clear_diagnostics(3)
    assert sim.regs[(0x3, 4)] == bytes(28)


def test_write_port_preserves_undocumented_bytes():
    # issue #9: bytes 10..13 and 17..19 are undocumented; a write must not
    # zero device state it does not model
    br, sim = make_bridge()
    rec = bytearray(sim.regs[(0x2, 1)])
    rec[10:14] = b"\xDE\xAD\xBE\xEF"
    rec[17:20] = b"\x12\x34\x56"
    sim.regs[(0x2, 1)] = bytes(rec)
    cfg = br.read_port(0)
    cfg.baud = 250000
    br.write_port(cfg)
    stored = sim.regs[(0x2, 1)]
    assert stored[10:14] == b"\xDE\xAD\xBE\xEF"
    assert stored[17:20] == b"\x12\x34\x56"
    assert br.read_port(0).baud == 250000


def test_write_port_rejects_bad_baud():
    br, _ = make_bridge()
    cfg = br.read_port(0)
    cfg.baud = 999999999
    with pytest.raises(ValueError):
        br.write_port(cfg)