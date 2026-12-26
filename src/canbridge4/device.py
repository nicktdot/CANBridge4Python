"""High-level CAN Bridge 4 device API."""
from __future__ import annotations

from .constants import (DEVICE_ID_WORD, HANDSHAKE_READ, MAX_RULES, REG_FILTER,
                        REG_MIRROR, REG_PORT, REG_REMAP, REG_STATUS,
                        FILTER_RULE_LEN, PORT_RECORD_LEN, REMAP_RULE_LEN)
from .models import Diagnostics, FilterRule, PortConfig, RemapRule
from .transport import SerialTransport, TransportError


class DeviceError(RuntimeError):
    pass


def _require_int(name: str, value) -> int:
    # bool is an int subclass — True/False must not pass as port/index/count
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an int, got {value!r}")
    return value


def _check_port(port: int) -> None:
    _require_int("port", port)
    if not 0 <= port <= 3:
        raise ValueError(f"port must be 0..3, got {port!r}")


def _check_idx(idx: int) -> None:
    _require_int("rule index", idx)
    if not 0 <= idx < MAX_RULES:
        raise ValueError(f"rule index must be 0..{MAX_RULES - 1}, got {idx!r}")


def _check_cleared(blob: bytes, what: str) -> None:
    # A landed clear reads all-zero; a never-written slot reads all-0xFF.
    # Any other record — even a DISABLED one, which unpacks valid=False —
    # means the zero write did not land (Bugbot on #38).
    if any(blob) and not all(b == 0xFF for b in blob):
        raise DeviceError(f"{what} not empty after clear")


def _check_remap_write(port: int) -> None:
    # CAN3's remap register 0xB is shared with the export/import aggregate;
    # live writes are proven on reg 0x5 (CAN0) only. Refuse CAN3 remap writes
    # until a vendor-client capture confirms the write map (issue #25). Reads
    # stay available — they are non-destructive and live-shape-proven.
    _check_port(port)
    if port == 3:
        raise DeviceError(
            "CAN3 remap writes use register 0xB, whose write map is unverified "
            "(it is shared with the export/import aggregate); refusing until a "
            "live capture confirms it — see issue #25")


class CANBridge4:
    """Configure and diagnose a CAN Bridge 4 over its USB-CDC config port.

    Example::

        from canbridge4 import CANBridge4
        with CANBridge4.open("/dev/ttyACM0") as br:
            print(br.device_id)            # 0xCB04
            cfg = br.read_port(0)
            cfg.baud = 500000
            br.write_port(cfg)             # write + read-back verify
    """

    def __init__(self, transport: SerialTransport):
        self._t = transport
        self.device_id: int | None = None
        self.version: str | None = None

    @classmethod
    def open(cls, device: str, timeout: float = 1.0) -> "CANBridge4":
        br = cls(SerialTransport.open(device, timeout=timeout))
        try:
            br.connect()
        except Exception:
            # a leaked COM handle blocks an immediate retry on Windows;
            # SerialTransport.close() swallows close errors, so the original
            # handshake exception propagates cleanly
            br.close()
            raise
        return br

    def __enter__(self) -> "CANBridge4":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def close(self) -> None:
        self._t.close()

    def connect(self) -> int:
        """Handshake (>R,1,1) and verify the CB04 identity word."""
        blob = self._t.read_reg(*HANDSHAKE_READ)
        h = blob.hex()
        if len(h) < 8:
            raise DeviceError(f"short handshake blob: {h}")
        device_id = int(h[3] + h[2] + h[1] + h[0], 16)
        version = h[4:8]
        if device_id != DEVICE_ID_WORD:
            raise DeviceError(
                f"not a CAN Bridge 4: id word 0x{device_id:04X} "
                f"(expected 0x{DEVICE_ID_WORD:04X})")
        # assign only after the identity check — a rejected instance stays
        # uninitialized instead of carrying a wrong device's identity
        self.device_id = device_id
        self.version = version
        return self.device_id

    # --- port configuration ------------------------------------------------
    def read_port(self, port: int) -> PortConfig:
        _check_port(port)
        blob = self._t.read_reg(REG_PORT, port + 1)
        return PortConfig.unpack(port, blob)

    def read_all_ports(self) -> list[PortConfig]:
        return [self.read_port(p) for p in range(4)]

    def write_port(self, cfg: PortConfig, verify: bool = True) -> None:
        _check_port(cfg.port)
        cfg.validate()
        # Blob-level read-modify-write: overlay only the modeled bytes and
        # preserve everything else (10..13, 17..19 are undocumented — every
        # capture holds zeros there, but zeroing them on write is unproven).
        modeled = cfg.pack()
        cur = self._t.read_reg(REG_PORT, cfg.port + 1)
        if len(cur) != PORT_RECORD_LEN:
            raise DeviceError(
                f"port {cfg.port} record length {len(cur)} != {PORT_RECORD_LEN}")
        blob = bytearray(cur)
        blob[0:10] = modeled[0:10]
        blob[14:17] = modeled[14:17]
        blob = bytes(blob)
        self._t.write_reg(REG_PORT, cfg.port + 1, blob)
        if verify:
            back = self._t.read_reg(REG_PORT, cfg.port + 1)
            if back != blob:
                raise DeviceError(
                    f"port {cfg.port} read-back mismatch:\n"
                    f"  wrote {blob.hex(' ')}\n  read  {back.hex(' ')}")

    # --- filter whitelist --------------------------------------------------
    def read_filter(self, port: int, idx: int) -> FilterRule:
        _check_port(port)
        _check_idx(idx)
        blob = self._t.read_reg(REG_FILTER[port], idx + 1)
        return FilterRule.unpack(blob)

    def read_filters(self, port: int, count: int = MAX_RULES) -> list[FilterRule]:
        _check_port(port)
        _require_int("count", count)
        if not 1 <= count <= MAX_RULES:
            raise ValueError(f"count must be 1..{MAX_RULES}, got {count!r}")
        return [self.read_filter(port, i) for i in range(count)]

    def write_filter(self, port: int, idx: int, rule: FilterRule,
                     verify: bool = True) -> None:
        _check_port(port)
        _check_idx(idx)
        blob = rule.pack()
        self._t.write_reg(REG_FILTER[port], idx + 1, blob)
        if verify and self._t.read_reg(REG_FILTER[port], idx + 1) != blob:
            raise DeviceError(f"filter {port}/{idx} read-back mismatch")

    def clear_filter(self, port: int, idx: int, verify: bool = True) -> None:
        _check_port(port)
        _check_idx(idx)
        self._t.write_reg(REG_FILTER[port], idx + 1, bytes(FILTER_RULE_LEN))
        if verify:
            _check_cleared(self._t.read_reg(REG_FILTER[port], idx + 1),
                           f"filter {port}/{idx}")

    # --- remap table -------------------------------------------------------
    def read_remap(self, port: int, idx: int) -> RemapRule:
        _check_port(port)
        _check_idx(idx)
        blob = self._t.read_reg(REG_REMAP[port], idx + 1)
        return RemapRule.unpack(blob)

    def read_remaps(self, port: int, count: int = MAX_RULES) -> list[RemapRule]:
        _check_port(port)
        _require_int("count", count)
        if not 1 <= count <= MAX_RULES:
            raise ValueError(f"count must be 1..{MAX_RULES}, got {count!r}")
        return [self.read_remap(port, i) for i in range(count)]

    def write_remap(self, port: int, idx: int, rule: RemapRule,
                    verify: bool = True) -> None:
        _check_remap_write(port)
        _check_idx(idx)
        blob = rule.pack()
        self._t.write_reg(REG_REMAP[port], idx + 1, blob)
        if verify and self._t.read_reg(REG_REMAP[port], idx + 1) != blob:
            raise DeviceError(f"remap {port}/{idx} read-back mismatch")

    def clear_remap(self, port: int, idx: int, verify: bool = True) -> None:
        _check_remap_write(port)
        _check_idx(idx)
        self._t.write_reg(REG_REMAP[port], idx + 1, bytes(REMAP_RULE_LEN))
        if verify:
            _check_cleared(self._t.read_reg(REG_REMAP[port], idx + 1),
                           f"remap {port}/{idx}")

    # --- diagnostics -------------------------------------------------------
    def read_diagnostics(self, port: int) -> Diagnostics:
        _check_port(port)
        blob = self._t.read_reg(REG_MIRROR, port + 1)
        return Diagnostics.unpack(port, blob)

    def clear_diagnostics(self, port: int) -> None:
        """No read-back verification by design: live bus traffic can increment
        the counters between the clear and any read-back, so an equality check
        would be flaky. A reset check is only meaningful on an idle port."""
        _check_port(port)
        from .constants import MIRROR_LEN
        self._t.write_reg(REG_MIRROR, port + 1, bytes(MIRROR_LEN))

    def read_status(self) -> bytes:
        return self._t.read_reg(REG_STATUS, 1)
