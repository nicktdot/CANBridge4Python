"""CLI tests — build_parser/main driven against a fake transport (no hardware)."""
import pytest

from canbridge4 import CANBridge4
from canbridge4 import cli
from canbridge4.transport import SerialTransport
from simulator import SimCANBridge4


@pytest.fixture
def rig(monkeypatch):
    sim = SimCANBridge4()
    br = CANBridge4(SerialTransport(sim, timeout=0.5))
    br.connect()
    monkeypatch.setattr(cli, "_open", lambda args: br)
    return sim, br


def run(argv):
    return cli.main(["--port", "/dev/null"] + argv)


def test_info_ok(rig, capsys):
    assert run(["info"]) == 0
    assert "0xCB04" in capsys.readouterr().out


def test_bad_baud_clean_error(rig, capsys):
    assert run(["set-port", "0", "--baud", "999999999"]) == 1
    err = capsys.readouterr().err
    assert err.startswith("error:") and "Traceback" not in err


def test_unknown_bool_value_rejected(rig, capsys):
    with pytest.raises(SystemExit) as e:
        run(["set-port", "0", "--term", "maybe"])
    assert e.value.code == 2
    assert "Traceback" not in capsys.readouterr().err


def test_bool_spellings(rig):
    assert run(["set-port", "0", "--term", "off"]) == 0
    assert rig[1].read_port(0).termination is False
    assert run(["set-port", "0", "--term", "YES"]) == 0
    assert rig[1].read_port(0).termination is True


def test_channel_out_of_range_rejected(rig, capsys):
    with pytest.raises(SystemExit) as e:
        run(["diag", "9"])
    assert e.value.code == 2
    assert "Traceback" not in capsys.readouterr().err


def test_zero_padded_channel_accepted(rig):
    # Bugbot round 2: the original type=int accepted "01"; keep that
    assert run(["diag", "01"]) == 0


def test_filters_empty_table_ok(rig, capsys):
    assert run(["filters", "0"]) == 0
    assert capsys.readouterr().out.strip() == ""


def test_set_filter_id_width_clean_error(rig, capsys):
    assert run(["set-filter", "0", "0", "--id", "0x18FF50E5",
                "--id-type", "STANDARD"]) == 1
    err = capsys.readouterr().err
    assert err.startswith("error:") and "Traceback" not in err
    assert rig[0].writes == []


def test_set_port_writes_and_verifies(rig, capsys):
    assert run(["set-port", "0", "--baud", "250000"]) == 0
    assert "read-back verified" in capsys.readouterr().out
    assert rig[1].read_port(0).baud == 250000


def test_set_remap_asymmetric_id_types(rig):
    # issue #7: std -> ext conversion must be expressible. NOTE: 0x1871 from
    # the issue text does NOT fit 11 bits — the #11 width guard rightly
    # refuses it as STANDARD; use a genuine standard ID in the example.
    assert run(["set-remap", "0", "0", "--src", "0x123",
                "--des", "0x0F010123", "--src-port", "1",
                "--src-id-type", "STANDARD", "--des-id-type", "EXTENDED"]) == 0
    back = rig[1].read_remap(0, 0)
    assert back.src_id_type.name == "STANDARD"
    assert back.des_id_type.name == "EXTENDED"
    assert back.src_id == 0x123 and back.des_id == 0x0F010123


def test_set_remap_id_type_shorthand_sets_both(rig):
    assert run(["set-remap", "0", "1", "--src", "0x123",
                "--des", "0x124", "--id-type", "STANDARD"]) == 0
    back = rig[1].read_remap(0, 1)
    assert back.src_id_type.name == back.des_id_type.name == "STANDARD"


def test_set_remap_per_side_overrides_shorthand(rig):
    assert run(["set-remap", "0", "2", "--src", "0x123",
                "--des", "0x0F010123", "--id-type", "STANDARD",
                "--des-id-type", "EXTENDED"]) == 0
    back = rig[1].read_remap(0, 2)
    assert back.src_id_type.name == "STANDARD"
    assert back.des_id_type.name == "EXTENDED"


def test_set_remap_issue_example_id_refused_as_standard(rig, capsys):
    # 0x1871 > 0x7FF: the issue's example ID cannot be STANDARD
    assert run(["set-remap", "0", "3", "--src", "0x1871",
                "--des", "0x0F011871", "--src-id-type", "STANDARD"]) == 1
    assert "does not fit STANDARD" in capsys.readouterr().err


def test_set_port_expert_roundtrip(rig):
    assert run(["set-port", "0", "--mode", "expert", "--brp", "9",
                "--tseg1", "5", "--tseg2", "2", "--sjw", "1"]) == 0
    cfg = rig[1].read_port(0)
    assert cfg.baud_mode.name == "EXPERT"
    assert (cfg.brp, cfg.tseg1, cfg.tseg2, cfg.sjw) == (9, 5, 2, 1)


def test_switch_to_expert_requires_brp(rig, capsys):
    assert run(["set-port", "0", "--mode", "expert"]) == 1
    assert "requires --brp" in capsys.readouterr().err
    assert rig[0].writes == []


def test_baud_refused_in_expert_mode(rig, capsys):
    run(["set-port", "0", "--mode", "expert", "--brp", "9"])
    assert run(["set-port", "0", "--baud", "500000"]) == 1
    assert "stale" in capsys.readouterr().err


def test_busoff_allowed_in_expert_mode(rig, capsys):
    # issue #61: busoff_ms is a real field at b10-11 in BOTH modes
    run(["set-port", "0", "--mode", "expert", "--brp", "9"])
    assert run(["set-port", "0", "--busoff", "100"]) == 0
    cfg = rig[1].read_port(0)
    assert cfg.baud_mode.name == "EXPERT" and cfg.busoff_ms == 100


def test_expert_to_preset_requires_baud(rig, capsys):
    run(["set-port", "0", "--mode", "expert", "--brp", "9", "--busoff", "100"])
    assert run(["set-port", "0", "--mode", "preset"]) == 1
    assert "requires --baud" in capsys.readouterr().err
    # issue #61: busoff persists across mode switches — only --baud is needed
    assert run(["set-port", "0", "--mode", "preset", "--baud", "500000"]) == 0
    cfg = rig[1].read_port(0)
    assert cfg.baud_mode.name == "PRESET" and cfg.busoff_ms == 100


def test_expert_flags_require_expert_mode(rig, capsys):
    assert run(["set-port", "0", "--brp", "9"]) == 1
    assert "require expert mode" in capsys.readouterr().err


@pytest.mark.parametrize("bad", ["0", "-1", "nan", "inf", "abc"])
def test_bad_timeout_rejected_at_argparse(bad, capsys):
    # issue #40: usage error before the port is ever opened
    with pytest.raises(SystemExit) as e:
        cli.main(["--port", "/dev/null", "--timeout", bad, "info"])
    assert e.value.code == 2
    assert "Traceback" not in capsys.readouterr().err


def test_ports_preset_line_unchanged(rig, capsys):
    assert run(["ports"]) == 0
    out = capsys.readouterr().out
    assert "CAN0: baud=500000 mode=PRESET" in out
    assert "busoff_ms=" in out


def test_ports_expert_shows_timing_not_stale_fields(rig, capsys):
    # issue #41: expert mode must show brp/tseg1/tseg2/sjw + rate + sample
    # point, not the stale baud or the mislabeled busoff_ms (= BRP)
    assert run(["set-port", "0", "--mode", "expert", "--brp", "9",
                "--tseg1", "5", "--tseg2", "2", "--sjw", "1"]) == 0
    capsys.readouterr()
    assert run(["ports"]) == 0
    line = [ln for ln in capsys.readouterr().out.splitlines()
            if ln.startswith("CAN0:")][0]
    assert "mode=EXPERT" in line
    assert "brp=9 tseg1=5 tseg2=2 sjw=1" in line
    assert "rate=1000000" in line          # 72M / (9 * 8)
    assert "sample=75.0%" in line          # (5+1)/8
    assert "baud=" not in line             # bps field is stale in expert
    assert "busoff_ms=" in line            # real field at b10-11 (issue #61)


def test_ports_expert_zero_brp_shows_na(rig, capsys):
    # Bugbot on #41: unpack does not enforce BRP_RANGE — a stored brp=0
    # must render N/A, not crash the whole listing with ZeroDivisionError.
    # pack() validates brp>=1, so write the record bytes directly.
    sim, br = rig
    rec = bytearray(sim.regs[(0x2, 1)])
    rec[0] = 0x10                      # EXPERT mode
    rec[4:6] = b"\x00\x00"             # brp = 0
    sim.regs[(0x2, 1)] = bytes(rec)
    assert run(["ports"]) == 0
    line = [ln for ln in capsys.readouterr().out.splitlines()
            if ln.startswith("CAN0:")][0]
    assert "rate=N/A" in line and "sample=N/A" in line


def test_remaps_unset_src_port_shows_any(rig, capsys):
    # issue #28: wire b17=0x00 ("unset/any") renders as any, not CAN-1
    from canbridge4 import RemapRule
    sim, br = rig
    blob = bytearray(RemapRule(src_id=0xA101, des_id=0xB202, src_port=1).pack())
    blob[17] = 0x00
    sim.regs[(0x5, 1)] = bytes(blob)
    assert run(["remaps", "0", "--count", "1"]) == 0
    assert "src_port=any" in capsys.readouterr().out


def test_tseg1_encodable_range():
    # issue #8 settled by live capture 2027-01-01: TSEG1=16 packs ns_byte(16)
    # = 0x01 and the firmware accepts it — the full GUI range 2..16 is valid.
    from canbridge4 import PortConfig
    from canbridge4.constants import BaudMode
    cfg = PortConfig(port=0, baud_mode=BaudMode.EXPERT, brp=9, tseg1=15)
    cfg.validate()
    cfg.pack()
    cfg.tseg1 = 16
    cfg.validate()
    blob = cfg.pack()
    assert blob[1] == 0x01               # captured P3 byte
    assert PortConfig.unpack(0, blob).tseg1 == 16
    cfg.tseg1 = 17
    with pytest.raises(ValueError):
        cfg.validate()                   # beyond the vendor GUI range
