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
<R,<regecho>,<subecho>,<blob>;   read response
<W,<regecho>,<subecho>;          write ack (bare on live firmware)
```

- `reg` and `sub` are hex in requests. The response echo is the **request
  token uppercased and right-padded with `0` to four characters** — not an
  arithmetic shift: `1`→`1000`, `01`→`0100`, `a1`→`A100`, `81`→`8100`
  (live-captured). The echo is ambiguous (`1` and `10` both echo `1000`),
  so validate by comparing against the expected token, never by decoding.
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
- **ns scalars** (flags, types, termination, TSEG1, …): one nibble-swapped
  byte, `ns_byte(value)` — identical to `value << 4` for 0..15. Live capture
  2027-01-01 proved TSEG1=16 packs `0x01` (issue #8), so the swap is the true
  encoding; `ns_byte` is self-inverse (decode = same op).

## Register map

| Reg | Meaning |
|---|---|
| `0x1` | device id / handshake |
| `0x2` | port records, sub 1..4 = CAN0..CAN3 (20 B) |
| `0x3` | diagnostic mirrors, sub 1..4 (28 B) |
| `0x4/0x6/0x8/0xA` | filter tables CAN0..3, sub N = rule N (11 B) |
| `0x5/0x7/0x9/0xB` | remap tables CAN0..3, sub N = rule N (18 B). The page's port is the TARGET; the rule carries the source port. `0xB` (CAN3) live-verified for add/edit/clear 2027-01-01 |
| `0x81` | CAN-core status page (4 B) |

The config export simply walks these same tables (a full export reads all
100 slots of every filter/remap table plus the port records); there is **no
separate export aggregate** at `0xB` — the earlier "collision" concern is
superseded by the 2027-01-01 capture. The Remap-page export is partial
(current port's 100 remap rows only); the DEVICE-page export is global.

## Port record (20 bytes)

| Offset | Field |
|---|---|
| b0 | baud mode ×0x10 (0 = preset/manual, 1 = expert) |
| b1 | expert TSEG1, ns scalar (16 → 0x01, live-verified; issue #8) |
| b2 | expert TSEG2, ns scalar |
| b3 | expert SJW, ns scalar |
| b4..5 | u16 LE ns: **BRP (expert only; zero in preset)**. Live-verified >15: BRP 18 → `21 00` (issue #3) |
| b6..9 | baud in bps, u32 LE ns (stale in expert mode) |
| b10..11 | u16 LE ns: **Bus-Off recovery ms, BOTH modes** (live-verified: 100 → `46 00`; issue #61 supersedes the old b4-5 mapping) |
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
| b2 | source frame type, ns scalar; **0 = vendor remap-page default** (the page has no frame selector; live-captured 2027-01-01), else 1 data / 2 remote / 3 both |
| b3 | destination ID type ×0x10 |
| b4 | destination frame ×0x10 (2 = remains unchanged, 1 = remote) |
| b5..8 | source ID, u32 LE ns |
| b9..12 | destination ID, u32 LE ns |
| b13..16 | remap count, u32 LE ns |
| b17 | source port ×0x10 (1-based: CAN0=1 … CAN3=4) |

Remapping applies on **egress**, matched by source port + ID type + frame type +
ID range → new ID range (range→range; one rule can shift a whole ID block).

Vendor GUI semantics (live-captured 2027-01-01): the Remap page's port selector
is the **target** port; the source-port field offers CAN0/CAN1/CAN2 and their
combinations. Source ID is a start/end range; the target end auto-mirrors the
source count (greyed out). An Apply also zeroes the next rule slot. Edits
overwrite the slot in place (no pre-clear); deleting a rule and applying an
empty list writes all-zeros.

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