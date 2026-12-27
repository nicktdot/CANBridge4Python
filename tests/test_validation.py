"""Validation guards — invalid inputs raise ValueError before any write."""
import pytest

from canbridge4 import (CANBridge4, FilterRule, FrameType, IdType, PortConfig,
                        RemapRule)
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


def test_expert_mode_skips_stale_busoff_validation():
    from canbridge4.constants import BaudMode
    # in EXPERT bytes 4-5 hold BRP; a stale busoff_ms must not block packing
    cfg = PortConfig(port=0, baud_mode=BaudMode.EXPERT, brp=9, tseg1=13,
                     tseg2=2, sjw=1, busoff_ms=99999)
    cfg.pack()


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
