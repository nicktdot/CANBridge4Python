"""Codec unit tests — known wire vectors captured from the live device."""
from canbridge4.codec import (build_read, build_write, decode_scalar,
                              decode_u32, echo_token, encode_scalar,
                              encode_u32, parse_response, split_frames)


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
    # issue #8, live capture 2027-01-01: scalars are nibble-swapped bytes;
    # TSEG1=16 packs 0x01 (<<4 would overflow). <=15 behavior unchanged.
    assert encode_scalar(16) == 0x01
    assert decode_scalar(0x01) == 16
    assert encode_scalar(13) == 0xD0
    for v in range(256):
        assert decode_scalar(encode_scalar(v)) == v
    for v in range(16):
        assert encode_scalar(v) == v << 4
    import pytest
    for bad in (-1, 256, True, 1.5):
        with pytest.raises(ValueError):
            encode_scalar(bad)


def test_u16_scalar_encodings_agree_to_15():
    # issues #3/#27: nibble-swap and plain x0x10 u16 agree for 0..15;
    # >15 LIVE-VERIFIED 2027-01-01 (busoff 100 -> 46 00, BRP 18 -> 21 00)
    from canbridge4.codec import decode_u16_scalar, encode_u16_scalar
    for v in range(16):
        assert encode_u16_scalar(v) == (v << 4).to_bytes(2, "little")
        assert decode_u16_scalar(encode_u16_scalar(v)) == v
    # captured >15 values, byte-exact
    assert encode_u16_scalar(100).hex() == "4600"
    assert encode_u16_scalar(18).hex() == "2100"
    assert decode_u16_scalar(bytes.fromhex("4600")) == 100
    assert decode_u16_scalar(bytes.fromhex("2100")) == 18
    assert encode_u16_scalar(18).hex() == "2100"
    assert decode_u16_scalar(encode_u16_scalar(1024)) == 1024


def test_build_frames():
    assert build_read(2, 1) == b">R,2,1;"
    assert build_write(4, 1, bytes.fromhex("1010")) == b">W,4,1,1010;"


def test_sub_index_is_hex_on_wire():
    # live capture: the vendor GUI sends >R,4,a; .. >R,4,f; for rules 9..14
    assert build_read(4, 10) == b">R,4,a;"
    assert build_read(4, 16) == b">R,4,10;"
    assert build_read(4, 100) == b">R,4,64;"
    assert build_write(5, 100, b"\x10") == b">W,5,64,10;"


def test_echo_token_right_pad_rule():
    # live-captured pairs: token uppercased, right-padded with 0 to 4 chars
    assert echo_token(1) == "1000"
    assert echo_token(0x01) == "1000"     # same value, same echo
    assert echo_token(0x11) == "1100"
    assert echo_token(0xA1) == "A100"
    assert echo_token(0x81) == "8100"
    assert echo_token(0xF5) == "F500"


def test_parse_keeps_raw_echoes():
    r = parse_response("<R,4000,0100,00 ;")
    assert r.reg_echo == "4000" and r.sub_echo == "0100"
    r = parse_response("<R,8100,1000,00 00 00 00 ;")
    assert r.reg_echo == "8100" and r.sub_echo == "1000"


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


def test_build_frames_reject_out_of_range_reg_sub():
    # issue #40: negatives emit malformed frames; >0xFFFF truncates the echo
    import pytest
    for reg, sub in [(-1, 1), (2, -1), (0x10000, 1), (2, 0x10000),
                     (True, 1), (2, False), (1.5, 1)]:
        with pytest.raises(ValueError):
            build_read(reg, sub)
        with pytest.raises(ValueError):
            build_write(reg, sub, b"\x10")
    assert build_read(0xFFFF, 0xFFFF) == b">R,ffff,ffff;"


def test_parse_malformed_hex_returns_none():
    # issue #35: non-hex and odd-length blobs must not leak ValueError
    assert parse_response("<R,1000,1000,ZZ;") is None
    assert parse_response("<R,1000,1000,40 B;") is None
    assert parse_response("<R,1000,1000,40 BC 41 0G ;") is None
    # well-formed frames still parse
    assert parse_response("<R,1000,1000,40 BC 41 01 ;").blob == bytes.fromhex("40bc4101")