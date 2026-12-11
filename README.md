# CANBridge4Python

A Python library and command-line tool for the **CAN Bridge 4** — an industrial
4-port isolated CAN bus bridge/hub from Guangzhou Kemei Intelligent Control
Technology Co., Ltd. (广州科美智控科技有限公司, KMRXXT).

![CAN Bridge 4](docs/img/product.png)

> Product page: <https://kmrxxt.com/productView.asp?ID=269>
>
> This is an independent, community-written Python driver. It is not affiliated
> with or endorsed by the manufacturer. The product description below is
> translated from the manufacturer's product page; all protocol details were
> independently reverse-engineered and live-verified on hardware.

---

## The product

**Industrial intelligent CAN bridge hub with independent electrical isolation.**

The CAN Bridge 4 is an industrial-grade CAN bus bridge/hub with **four
independently electrically-isolated CAN interfaces**. It performs CAN bus
repeating/hubbing and store-and-forward bridging between CAN networks running
at **different bit rates**. It is intended for automotive electronics, industrial
automation, security systems, smart instrumentation and similar applications.
Each channel's bit rate, ID filtering and ID remapping are configured over a
USB Type-C connection to a PC.

### Features

- Simple **USB Type-C** configuration interface; can be USB-powered.
- **4 CAN interfaces**, each with **1.5 kV independent electrical isolation** and
  reinforced ESD protection.
- **CAN 2.0A/B** standard, protocol-transparent, **any bit rate from 5 kbps to
  1 Mbps**.
- Friendly configuration software with rich diagnostic information.
- **100 ID filter whitelist rules** and **100 ID remap rules** per port.
- **110-node** bus load capability; compatible with 24 V CAN systems.
- **Rotary encoder** for quick bit-rate switching.
- **30 µs** forwarding delay, **2000-frame FIFO** per port, status LED indication.
- **9–30 VDC** wide supply, slim modular design, removable terminals, standard
  **35 mm DIN-rail** mounting.

### Typical applications

1. Isolation protection, interference suppression, bus fault analysis/diagnostics.
2. Repeating/extending distance, network expansion, changing network topology.
3. Bridging devices at different bit rates — interconnecting CAN networks that
   run at different speeds.
4. Using ID filtering to forward selectively and control segment load.
5. Using ID remapping to reassign IDs and distinguish devices.

### Specifications

| Item | Min | Typ | Max | Unit |
|---|---|---|---|---|
| Terminal supply voltage | 9 | 24 | 30 | VDC |
| USB supply voltage | | 5 | 5.5 | VDC |
| Current (@24 VDC) | | 25 | 60 | mA |
| Operating temperature | −25 | 25 | 70 | °C |
| Storage temperature | −25 | 25 | 85 | °C |
| Humidity | | | 95% (non-condensing) | |
| CAN bus isolation voltage | | 1500 | | VDC |
| ESD protection | 3 A @ 8 kV contact (8/20 µs) | | | |
| Protection voltage | | 24 | | V |
| CAN receive common-mode voltage | −24 | | 24 | V |
| Bit rate | 5 kbps | | 1 Mbps | |
| Forwarding delay | | 30 µs (@1 Mbps, one way) | | |
| Throughput | | 7500 frames/s (@1 Mbps, std data, DLC=8) | | |
| Dimensions | | 26 × 115 × 100 | | mm |
| Mounting | | 35 mm DIN rail | | |

**In the box:** 1 × module, 5 × removable 4-pin terminals.

---

## This library

`canbridge4` speaks the bridge's USB-CDC ASCII configuration protocol directly —
no vendor software or Windows required. It provides:

- **Device discovery / identity** (CB04 handshake)
- **Per-port configuration** — bit rate (preset or expert bit-time), routing,
  120 Ω termination, remote-frame filtering, Bus-Off recovery limit
- **ID filter whitelists** (100 rules/port)
- **ID remapping** (100 rules/port, range→range, std/ext, frame-type conversion)
- **Diagnostics** — per-port counters / error state
- A **CLI** for all of the above
- An **offline simulator** and test suite (no hardware needed to develop)

### Installation

```bash
pip install .            # from a checkout
# or, once published:
pip install canbridge4
```

Requires Python 3.10+ and [pyserial](https://pypi.org/project/pyserial/).

### CLI

```bash
canbridge4 --port /dev/ttyACM0 info
canbridge4 --port /dev/ttyACM0 ports
canbridge4 --port /dev/ttyACM0 set-port 0 --baud 500000 --forward 1,2 --term true
canbridge4 --port /dev/ttyACM0 filters 0
canbridge4 --port /dev/ttyACM0 set-filter 0 0 --id 0x18FF50E5 --id-type EXTENDED
canbridge4 --port /dev/ttyACM0 remaps 0
canbridge4 --port /dev/ttyACM0 set-remap 0 0 --src 0x123 --des 0x0F010123 --src-port 1 --src-id-type STANDARD --des-id-type EXTENDED
canbridge4 --port /dev/ttyACM0 diag 3
canbridge4 --port /dev/ttyACM0 clear-diag 3
```

The config port enumerates as a standard USB CDC-ACM serial device (Linux
`/dev/ttyACM*`, no driver needed; Windows 8+ driver-free). Bit rate is 115200 8N1.

### Python API

```python
from canbridge4 import CANBridge4, FilterRule, RemapRule, IdType, DesFrame

with CANBridge4.open("/dev/ttyACM0") as br:
    print(hex(br.device_id))            # 0xcb04

    # Port configuration
    cfg = br.read_port(0)
    cfg.baud = 500000
    cfg.forward_to = {1, 2}             # CAN0 -> CAN1, CAN2
    cfg.termination = True
    cfg.remote_filter = True
    br.write_port(cfg)                  # write + read-back verify

    # ID filter whitelist (pass_count is a nibble, 0..15; wider encodings
    # are unverified — see issue #9)
    br.write_filter(0, 0, FilterRule(id_type=IdType.EXTENDED, id=0x0F010000,
                                     pass_count=1))

    # ID remap (range -> range)
    br.write_remap(0, 0, RemapRule(src_id=0x0000, des_id=0x0F010000,
                                   count=0x10000, src_port=1,
                                   des_frame=DesFrame.REMAINS_UNCHANGED))

    # Diagnostics
    print(br.read_diagnostics(3))
```

Every write is followed by a read-back verification by default (`verify=True`);
pass `verify=False` to skip.

### Development / tests

```bash
python -m pytest tests/ -q
```

The suite runs entirely against an offline device simulator (`tests/simulator.py`)
— no hardware required.

---

## Protocol

The configuration protocol is plain ASCII over the USB-CDC serial port:
`>R,<reg>,<sub>;` reads and `>W,<reg>,<sub>,<hexblob>;` writes, with `<…;`
responses. Multi-byte numbers use a nibble-swapped little-endian encoding; small
scalar fields are stored ×0x10. See **[docs/protocol.md](docs/protocol.md)** for
the full register map, record layouts and encoding rules.

## License

MIT — see [LICENSE](LICENSE). The product name, description and image are the
property of Guangzhou Kemei Intelligent Control Technology Co., Ltd. and are used
here for identification and interoperability purposes.