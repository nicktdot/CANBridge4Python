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
