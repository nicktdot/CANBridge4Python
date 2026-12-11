# CAN Bridge 4 — configuration protocol reference

Reverse-engineered from the vendor KM Tools client and live-verified on
hardware. The bridge is configured over its **USB-CDC serial port** (115200
8N1); this is separate from the four CAN buses, so configuration traffic does
not load the CAN networks.

## Framing

Plain ASCII, `;`-terminated, no address prefix:

```
>R,<reg>,<sub>;                  read request
>W,<reg>,<sub>,<hexblob>;        write request
<R,<reg>000,<sub*1000>,<blob>;   read response
<W,<reg>000,<sub*1000>;          write ack (bare on live firmware)
```

- `reg` and `sub` are hex in requests. The response echoes the register
  right-padded to 4 hex digits (`reg<<12`) and the sub-block as `sub*0x1000`.
- Replies are wrapped in `\n`; the read blob is **space-separated hex bytes**.
- Live firmware acknowledges a write with a **bare** `<W,…;` (no blob echo) —
  verify writes by reading the register back.

### Handshake / identity

`>R,1,1;` → `<R,1000,1000,40 BC 41 01 ;`. The 4-byte payload's hex string,
read in character order 3,2,1,0, gives the device id word: `CB04` for the
CAN Bridge 4 (`CB02`/`CB03` are the 2/3-port variants). Characters 4–7 carry a
version field.

## Encodings

- **ns integers** (IDs, counts, baud): little-endian, each byte's nibbles
  swapped. `encode_u32(v) = bytes(swap_nibbles(b) for b in v.to_bytes(4,'little'))`.
  Example: `500000 → 02 1A 70 00`, `0xA101 → 10 1A 00 00`.
- **×0x10 scalars** (flags, types, termination, …): `value << 4` in one byte.

## Register map

| Reg | Meaning |
|---|---|
| `0x1` | device id / handshake |
| `0x2` | port records, sub 1..4 = CAN0..CAN3 (20 B) |
| `0x3` | diagnostic mirrors, sub 1..4 (28 B) |
| `0x4/0x6/0x8/0xA` | filter tables CAN0..3, sub N = rule N (11 B) |
| `0x5/0x7/0x9/0xB` | remap tables CAN0..3, sub N = rule N (18 B) |
| `0x81` | CAN-core status page (4 B) |
| `0xB` | export/import aggregate |

## Port record (20 bytes)

| Offset | Field |
|---|---|
| b0 | baud mode ×0x10 (0 = preset/manual, 1 = expert) |
| b1 | expert TSEG1 ×0x10 |
| b2 | expert TSEG2 ×0x10 |
| b3 | expert SJW ×0x10 |
| b4..5 | u16 ×0x10: Bus-Off recovery ms (preset) **or** BRP (expert) |
| b6..9 | baud in bps, u32 LE ns |
| b14 | routing/enable bitmask ×0x10 |
| b15 | remote-frame filter ×0x10 |
| b16 | 120 Ω termination ×0x10 |

**Routing byte14** (the ×0x10 nibble): bit *P* = port *P* **enable** (the "self"
bit); bit *Q* (Q≠P) = forward to port *Q*. A disabled port reads `0x00`.
Disabling gates forwarding only — the CAN controller stays active.

**Expert bit-time:** `bit_rate = 72 MHz / (BRP × (TSEG1+TSEG2+1))`,
`sample = (TSEG1+1)/(TSEG1+TSEG2+1)`. Limits: BRP 1–1024, TSEG1 2–16,
TSEG2 1–8, SJW 1–4. Defaults 9/13/2/1 = 500 kbps @ 87.5%. In expert mode the
bps field is stale (the rate comes from the timing). MANUAL mode stores plain
ns-bps with no mode byte.

## Filter rule (11 bytes)

| Offset | Field |
|---|---|
| b0 | valid ×0x10 |
| b1 | ID type ×0x10 (0 std, 1 ext) |
| b2 | frame type ×0x10 (1 data, 2 remote, 3 both) |
| b3..6 | ID, u32 LE ns |
| b7 | pass count ×0x10 |

The valid byte **is** the enable — there is no separate enable record. An
unused slot reads `0xFF…` (never written) or zeros (cleared); both mean empty.

## Remap rule (18 bytes)

| Offset | Field |
|---|---|
| b0 | valid ×0x10 |
| b1 | source ID type ×0x10 |
| b2 | source frame type ×0x10 |
| b3 | destination ID type ×0x10 |
| b4 | destination frame ×0x10 (2 = remains unchanged, 1 = remote) |
| b5..8 | source ID, u32 LE ns |
| b9..12 | destination ID, u32 LE ns |
| b13..16 | remap count, u32 LE ns |
| b17 | source port ×0x10 (1-based: CAN0=1 … CAN3=4) |

Remapping applies on **egress**, matched by source port + ID type + frame type +
ID range → new ID range (range→range; one rule can shift a whole ID block).

## Diagnostics mirror (reg 3, 28 bytes, partially decoded)

b4..7 baud (ns); b8/b9/b10 error counters/status (TEC/REC/LEC family);
b0/b2/b3 bus-status/error-type flags; b20..21 and b24..25 packet counters
(u16 LE). Clear counters by writing zeros to the mirror. The per-frame
"COMM TRAFFIC" sniff present in KM Tools is **not implemented on the CB04**
(model-gated); diagnostics here are the counter summary only.

## Notes

- A single-port Port-Parameter write preserves the other ports; a batch apply
  rewrites all four port records (including routing) — write routing explicitly.
- The factory default bit rate is 50 kbps (rotary in "User" position).