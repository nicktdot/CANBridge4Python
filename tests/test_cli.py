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
