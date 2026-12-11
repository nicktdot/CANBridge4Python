"""Offline CAN Bridge 4 simulator — stands in for hardware in the test suite.

A file-like object (read/write/flush/close) that speaks the ASCII config
protocol and keeps a register store, so the library can be exercised end to end
without a device.
"""
from __future__ import annotations

import re

from canbridge4.codec import build_read, build_write, encode_u32
from canbridge4.constants import (FILTER_RULE_LEN, PORT_RECORD_LEN,
                                  REG_FILTER, REG_ID, REG_MIRROR, REG_PORT,
                                  REG_REMAP, REG_STATUS, REMAP_RULE_LEN,
                                  MIRROR_LEN)
from canbridge4.models import PortConfig


class SimCANBridge4:
    def __init__(self):
        self._out = b""
        self.regs: dict[tuple[int, int], bytes] = {}
        self.writes: list[tuple[int, int, bytes]] = []
        # handshake blob: id word CB04 (chars 3,2,1,0 of "40bc4101")
        self.regs[(REG_ID, 1)] = bytes.fromhex("40bc4101")
        for p in range(4):
            self.regs[(REG_PORT, p + 1)] = PortConfig(port=p, baud=500000,
                                                      forward_to=set()).pack()
            self.regs[(REG_MIRROR, p + 1)] = bytes(MIRROR_LEN)
            for idx in range(1, 101):
                self.regs[(REG_FILTER[p], idx)] = bytes(FILTER_RULE_LEN)
                self.regs[(REG_REMAP[p], idx)] = bytes(REMAP_RULE_LEN)
        self.regs[(REG_STATUS, 1)] = bytes(4)

    # file-like interface ---------------------------------------------------
    def write(self, data: bytes) -> int:
        text = data.decode("ascii", errors="replace")
        for cmd in text.split(";"):
            cmd = cmd.strip()
            if cmd:
                self._handle(cmd + ";")
        return len(data)

    def read(self, n: int = 256) -> bytes:
        out, self._out = self._out[:n], self._out[n:]
        return out

    def flush(self):
        pass

    def close(self):
        pass

    # protocol --------------------------------------------------------------
    def _handle(self, cmd: str):
        m = re.match(r">([RW]),([0-9a-fA-F]+),([0-9a-fA-F]+)(?:,(.*))?;", cmd)
        if not m:
            return
        verb, reg_s, sub_s, blob_s = m.groups()
        reg, sub = int(reg_s, 16), int(sub_s, 16)
        # live-device echo rule: request token uppercased, right-padded to 4
        regf = reg_s.upper().ljust(4, "0")[:4]
        subf = sub_s.upper().ljust(4, "0")[:4]
        if verb == "R":
            blob = self.regs.get((reg, sub), bytes(20))
            spaced = " ".join(f"{b:02X}" for b in blob)
            self._out += f"\n<R,{regf},{subf},{spaced} ;\n".encode()
        else:
            blob = bytes.fromhex(re.sub(r"\s+", "", blob_s or ""))
            self.regs[(reg, sub)] = blob
            self.writes.append((reg, sub, blob))
            self._out += f"\n<W,{regf},{subf};\n".encode()