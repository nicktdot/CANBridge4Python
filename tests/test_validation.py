"""Validation guards — invalid inputs raise ValueError before any write."""
import pytest

from canbridge4 import (CANBridge4, FilterRule, FrameType, IdType,
                        PortConfig, RemapRule)
from canbridge4.transport import SerialTransport
from simulator import SimCANBridge4


def make_bridge():
    sim = SimCANBridge4()
    br = CANBridge4(SerialTransport(sim, timeout=0.5))
    br.connect()
    return br, sim


@pytest.mark.parametrize("port", [-1, 4, 9])
def test_bad_port_refused_everywhere(port):
    br, sim = make_bridge()
    for fn in (lambda: br.read_port(port),
               lambda: br.read_filter(port, 0),
               lambda: br.read_remap(port, 0),
               lambda: br.read_diagnostics(port),
               lambda: br.clear_filter(port, 0),
               lambda: br.clear_remap(port, 0),
               lambda: br.clear_diagnostics(port),
               lambda: br.write_filter(port, 0, FilterRule()),
               lambda: br.write_remap(port, 0, RemapRule())):
        with pytest.raises(ValueError):
            fn()
    assert sim.writes == []


@pytest.mark.parametrize("idx", [-1, 100, 1000])
def test_bad_rule_index_refused(idx):
    br, sim = make_bridge()
    for fn in (lambda: br.read_filter(0, idx),
               lambda: br.read_remap(0, idx),
               lambda: br.write_filter(0, idx, FilterRule()),
               lambda: br.write_remap(0, idx, RemapRule()),
               lambda: br.clear_filter(0, idx),
               lambda: br.clear_remap(0, idx)):
        with pytest.raises(ValueError):
            fn()
    assert sim.writes == []


def test_forward_destination_out_of_range():
    cfg = PortConfig(port=0, forward_to={9})
    with pytest.raises(ValueError):
        cfg.validate()


def test_forward_self_refused():
    cfg = PortConfig(port=0, forward_to={0, 3})
    with pytest.raises(ValueError):
        cfg.validate()


def test_standard_id_width_enforced():
    with pytest.raises(ValueError):
        FilterRule(id_type=IdType.STANDARD, id=0x800).pack()
    FilterRule(id_type=IdType.STANDARD, id=0x7FF).pack()  # boundary ok


def test_extended_id_width_enforced():
    with pytest.raises(ValueError):
        FilterRule(id_type=IdType.EXTENDED, id=0x20000000).pack()
    with pytest.raises(ValueError):
        RemapRule(src_id=0x20000000).pack()
    RemapRule(src_id=0x1FFFFFFF, des_id=0x1FFFFFFF).pack()  # boundary ok


def test_remap_src_port_range():
    for bad in (-1, 4):
        with pytest.raises(ValueError):
            RemapRule(src_port=bad).pack()


def test_remap_count_positive():
    with pytest.raises(ValueError):
        RemapRule(count=0).pack()


def test_filter_pass_count_nibble():
    with pytest.raises(ValueError):
        FilterRule(pass_count=16).pack()
    FilterRule(pass_count=15).pack()  # boundary ok


def test_refused_write_never_touches_transport():
    br, sim = make_bridge()
    with pytest.raises(ValueError):
        br.write_filter(0, 0, FilterRule(id_type=IdType.STANDARD, id=0x18FF50E5))
    with pytest.raises(ValueError):
        br.write_remap(0, 0, RemapRule(src_port=-1))
    assert sim.writes == []


@pytest.mark.parametrize("bad", [True, False, 1.0, "0", None])
def test_bool_and_non_int_port_refused(bad):
    # issue #40: bool is an int subclass — True must not pass as port 1
    br, sim = make_bridge()
    for fn in (lambda: br.read_port(bad),
               lambda: br.read_filter(bad, 0),
               lambda: br.read_remap(bad, 0),
               lambda: br.write_filter(bad, 0, FilterRule()),
               lambda: br.write_remap(bad, 0, RemapRule()),
               lambda: br.clear_filter(bad, 0),
               lambda: br.clear_remap(bad, 0)):
        with pytest.raises(ValueError):
            fn()
    assert sim.writes == []


@pytest.mark.parametrize("bad", [True, False, 0.0, "0"])
def test_bool_and_non_int_index_refused(bad):
    br, sim = make_bridge()
    for fn in (lambda: br.read_filter(0, bad),
               lambda: br.write_remap(0, bad, RemapRule())):
        with pytest.raises(ValueError):
            fn()
    assert sim.writes == []


@pytest.mark.parametrize("bad", [5.5, True, False, "5"])
def test_non_int_count_refused_cleanly(bad):
    # issue #40: a float count passed the range check then died in range()
    br, _ = make_bridge()
    with pytest.raises(ValueError):
        br.read_filters(0, bad)
    with pytest.raises(ValueError):
        br.read_remaps(0, bad)


def test_u16_scalar_bounds():
    # issue #27: >0xFFFF silently truncated to 0000 before the fix
    from canbridge4.codec import encode_u16_scalar
    assert encode_u16_scalar(0xFFFF) == b"\xff\xff"
    for bad in (0x10000, -1, True, 1.5):
        with pytest.raises(ValueError):
            encode_u16_scalar(bad)


def test_port_pack_validates():
    # issue #27: pack() must not serialize invalid configs for direct callers
    with pytest.raises(ValueError):
        PortConfig(port=0, baud=1).pack()
    with pytest.raises(ValueError):
        PortConfig(port=0, baud_mode=7).pack()
    with pytest.raises(ValueError):
        PortConfig(port=0, busoff_ms=0x10000).pack()
    PortConfig(port=0, busoff_ms=0xFFFF).pack()      # boundary ok


def test_busoff_validated_and_persisted_in_expert():
    from canbridge4.constants import BaudMode
    # issue #61 supersedes the old mode-multiplexed model: busoff_ms is a
    # real field (b10-11) in expert mode too — validated, and round-trips
    cfg = PortConfig(port=0, baud_mode=BaudMode.EXPERT, brp=9, tseg1=13,
                     tseg2=2, sjw=1, busoff_ms=100)
    back = PortConfig.unpack(0, cfg.pack())
    assert back.busoff_ms == 100 and back.brp == 9
    cfg.busoff_ms = 0x10000
    with pytest.raises(ValueError):
        cfg.pack()


def test_remap_range_end_enforced():
    # issue #28: start IDs fit but the inclusive range overflows the width
    with pytest.raises(ValueError, match="source remap range"):
        RemapRule(src_id=0x7F0, count=32, src_id_type=IdType.STANDARD,
                  des_id=0x100).pack()
    RemapRule(src_id=0x7F0, count=16, src_id_type=IdType.STANDARD,
              des_id=0x100).pack()           # 0x7F0+15 = 0x7FF boundary ok
    with pytest.raises(ValueError, match="destination remap range"):
        RemapRule(src_id=0x100, des_id=0x7FF, count=2,
                  src_id_type=IdType.STANDARD, des_id_type=IdType.STANDARD).pack()


def test_frame_type_enums_validated():
    # issue #28: raw ints outside the enums must not pack invalid wire bytes
    with pytest.raises(ValueError):
        FilterRule(frame_type=9).pack()
    # src_frame=0 is the captured vendor remap-page default (2027-01-01) —
    # legal; other out-of-enum values still rejected
    RemapRule(src_frame=0).pack()
    with pytest.raises(ValueError):
        RemapRule(src_frame=9).pack()
    with pytest.raises(ValueError):
        RemapRule(des_frame=9).pack()


def test_remap_unpack_src_port_sentinel_and_bounds():
    # issue #28: wire 0x00 = "unset/any" is a documented stored state — it
    # must stay readable (-1 sentinel), while wire >0x40 is truly invalid
    base = RemapRule(src_id=0xA101, des_id=0xB202, src_port=1).pack()
    unset = bytearray(base)
    unset[17] = 0x00
    r = RemapRule.unpack(bytes(unset))
    assert r.valid and r.src_port == -1
    bad = bytearray(base)
    bad[17] = 0x50
    with pytest.raises(ValueError):
        RemapRule.unpack(bytes(bad))
    bad[0] = 0x00                        # disabled rule: fallback, no crash
    assert RemapRule.unpack(bytes(bad)).valid is False
    with pytest.raises(ValueError):
        RemapRule(src_port=-1).pack()    # sentinel is not writable


def test_raw_integer_id_types_raise_valueerror_not_attributeerror():
    # Bugbot round 2: models accept raw ints for id_type; the width guard
    # must still raise ValueError (not AttributeError on .name)
    with pytest.raises(ValueError):
        FilterRule(id_type=0, id=0x800).pack()
    with pytest.raises(ValueError):
        RemapRule(src_id_type=1, src_id=0x20000000).pack()
    FilterRule(id_type=0, id=0x7FF).pack()      # raw STANDARD boundary ok
    with pytest.raises(ValueError):
        FilterRule(id_type=7, id=0x100).pack()  # invalid type value


def test_can3_remap_live_verified():
    # issues #4/#25, live capture 2027-01-01: CAN3 remap writes use reg 0xB
    # sub N (add/edit/clear read-back verified); no export collision exists.
    from canbridge4.constants import REG_REMAP
    from canbridge4.transport import SerialTransport
    from simulator import SimCANBridge4
    r = RemapRule(src_id=0x7A1, des_id=0x7B1, count=1, src_port=0,
                  src_id_type=IdType.STANDARD, des_id_type=IdType.STANDARD,
                  src_frame=0)
    assert r.pack().hex(" ") == (
        "10 00 00 00 20 1a 70 00 00 1b 70 00 00 10 00 00 00 10")
    sim = SimCANBridge4()
    br = CANBridge4(SerialTransport(sim, timeout=0.5))
    br.connect()
    br.write_remap(3, 0, r)                     # no guard — live-verified
    assert sim.regs[(REG_REMAP[3], 1)] == r.pack()
    back = br.read_remap(3, 0)
    assert (back.src_id, back.des_id, back.count, back.src_port) == (
        0x7A1, 0x7B1, 1, 0)
    r.count = 2
    br.write_remap(3, 0, r)                     # in-place overwrite
    assert br.read_remap(3, 0).count == 2
    br.clear_remap(3, 0)                        # explicit zero clear
    assert sim.regs[(REG_REMAP[3], 1)] == bytes(18)


def test_filter_pass_count_is_id_span():
    # issues #9/#28, live capture 2027-01-01: GUI start 0x321 end 0x325
    # wrote byte7=0x50 (=5) — pass_count is the consecutive-ID span.
    f = FilterRule(id=0x321, id_type=IdType.STANDARD,
                   frame_type=FrameType.DATA, pass_count=5)
    assert f.pack().hex(" ") == "10 00 10 12 30 00 00 50 00 00 00"
    assert FilterRule.unpack(f.pack()).pass_count == 5
    FilterRule(id=0x7FF, id_type=IdType.STANDARD, pass_count=1).pack()
    with pytest.raises(ValueError, match="span"):
        FilterRule(id=0x7FF, id_type=IdType.STANDARD, pass_count=2).pack()
    FilterRule(id=0x1FFFFFFF, pass_count=1).pack()      # extended boundary
    with pytest.raises(ValueError, match="span"):
        FilterRule(id=0x1FFFFFFF, pass_count=2).pack()


def test_port_record_matches_live_captures():
    # issue #61: byte-exact pins of the three 2027-01-01 captured CAN1
    # records (vendor KM Tools writes, read-back verified on the device).
    from canbridge4.constants import BaudMode
    routing = dict(port=1, enabled=True, forward_to={0, 3},
                   termination=True, remote_filter=True)
    p1 = PortConfig(baud=500000, baud_mode=BaudMode.PRESET, busoff_ms=100,
                    **routing)
    assert p1.pack().hex(" ") == (
        "00 00 00 00 00 00 02 1a 70 00 46 00 00 00 b0 10 10 00 00 00")
    p2 = PortConfig(baud=500000, baud_mode=BaudMode.EXPERT, brp=18,
                    tseg1=13, tseg2=2, sjw=1, busoff_ms=100, **routing)
    assert p2.pack().hex(" ") == (
        "10 d0 20 10 21 00 02 1a 70 00 46 00 00 00 b0 10 10 00 00 00")
    p3 = PortConfig(baud=500000, baud_mode=BaudMode.EXPERT, brp=18,
                    tseg1=16, tseg2=2, sjw=1, busoff_ms=100, **routing)
    assert p3.pack().hex(" ") == (
        "10 01 20 10 21 00 02 1a 70 00 46 00 00 00 b0 10 10 00 00 00")
    for cfg, blob in ((p1, p1.pack()), (p2, p2.pack()), (p3, p3.pack())):
        back = PortConfig.unpack(1, blob)
        assert back.busoff_ms == 100           # b10-11 in BOTH modes
        assert back.baud == 500000
        assert back.forward_to == {0, 3}
    assert PortConfig.unpack(1, p2.pack()).brp == 18
    assert PortConfig.unpack(1, p3.pack()).tseg1 == 16
    # busoff range validated in both modes now
    with pytest.raises(ValueError):
        PortConfig(port=0, baud=500000, baud_mode=BaudMode.EXPERT, brp=9,
                   busoff_ms=0x10000).validate()
    # preset unpack returns expert-field DEFAULTS (undefined on the wire)
    preset_back = PortConfig.unpack(1, p1.pack())
    assert (preset_back.brp, preset_back.tseg1) == (9, 13)
