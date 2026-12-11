"""Codec unit tests — known wire vectors captured from the live device."""
from canbridge4.codec import (build_read, build_write, decode_scalar,
                              decode_u32, encode_scalar, encode_u32,
                              parse_response, split_frames)


def test_ns_u32_known_vectors():
    assert encode_u32(500000).hex() == "021a7000"
    assert encode_u32(125000).hex() == "848e1000"
    assert encode_u32(250000).hex() == "090d3000"
    assert encode_u32(1000000).hex() == "0424f000"
    assert encode_u32(0xA101).hex() == "101a0000"
    assert encode_u32(0xB202).hex() == "202b0000"


def test_ns_u32_roundtrip():
    for v in (0, 1, 50000, 0xA101, 0x18FF50E5, 0xFFFFFFFF):
        assert decode_u32(encode_u32(v)) == v


def test_scalar():
    assert encode_scalar(1) == 0x10
    assert encode_scalar(7) == 0x70
    assert decode_scalar(0x10) == 1
    assert decode_scalar(0xF0) == 15


def test_build_frames():
    assert build_read(2, 1) == b">R,2,1;"
    assert build_write(4, 1, bytes.fromhex("1010")) == b">W,4,1,1010;"


def test_parse_read_response():
    r = parse_response("\n<R,2000,1000,00 00 02 1A 70 ;\n")
    assert r.verb == "R" and r.reg == 2 and r.sub == 1
    assert r.blob == bytes.fromhex("0000021a70")


def test_parse_bare_write_ack():
    r = parse_response("<W,2000,1000;")
    assert r.verb == "W" and r.reg == 2 and r.sub == 1 and r.blob is None


def test_split_frames():
    frames, rem = split_frames(b"\n<R,1000,1000,40 BC ;\n<R,2000,1000,00 ;\npar")
    assert len(frames) == 2
    assert frames[0].endswith(";")
    assert rem == b"\npar"