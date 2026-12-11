"""Status page (reg 0x81) — echo handling and read validation (issue #4)."""
import pytest

from canbridge4 import CANBridge4
from canbridge4.codec import echo_token, parse_response
from canbridge4.transport import SerialTransport, TransportError
from simulator import SimCANBridge4


def make_bridge():
    sim = SimCANBridge4()
    br = CANBridge4(SerialTransport(sim, timeout=0.5))
    br.connect()
    return br, sim


def test_status_echo_token():
    # the device right-pads the request token: 0x81 -> "8100", not "81000"
    assert echo_token(0x81) == "8100"
    r = parse_response("<R,8100,1000,00 00 00 00 ;")
    assert r is not None and r.reg_echo == "8100" and r.sub_echo == "1000"
    assert r.blob == bytes(4)


def test_read_status_works():
    br, _ = make_bridge()
    assert br.read_status() == bytes(4)


def test_read_status_rejects_wrong_echo():
    br, sim = make_bridge()
    # a stale frame from another register must not be accepted as the status
    sim._out = b"\n<R,3000,1000,00 00 00 00 ;\n"
    with pytest.raises(TransportError):
        br.read_status()
