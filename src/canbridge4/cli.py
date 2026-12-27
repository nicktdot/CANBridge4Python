"""Command-line interface for the CAN Bridge 4.

    canbridge4 --port /dev/ttyACM0 info
    canbridge4 --port /dev/ttyACM0 ports
    canbridge4 --port /dev/ttyACM0 set-port 0 --baud 500000 --forward 1,2
    canbridge4 --port /dev/ttyACM0 filters 0
    canbridge4 --port /dev/ttyACM0 diag 3
"""
from __future__ import annotations

import argparse
import math
import sys

from . import __version__
from .constants import BaudMode, DesFrame, FrameType, IdType
from .device import CANBridge4, DeviceError
from .models import FilterRule, RemapRule
from .transport import TransportError


def _parse_ports(s: str) -> set[int]:
    if not s:
        return set()
    return {int(x) for x in s.split(",") if x.strip() != ""}


def _parse_bool(s: str) -> bool:
    v = s.strip().lower()
    if v in ("1", "true", "yes", "on"):
        return True
    if v in ("0", "false", "no", "off"):
        return False
    raise argparse.ArgumentTypeError(
        f"expected true/false/yes/no/1/0, got {s!r}")


def _parse_channel(s: str) -> int:
    # plain decimal, like the original type=int — int(s, 0) would reject
    # zero-padded values such as "01" (Bugbot round 2)
    try:
        v = int(s)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"channel must be an integer 0..3, got {s!r}") from None
    if not 0 <= v <= 3:
        raise argparse.ArgumentTypeError(f"channel must be 0..3, got {s!r}")
    return v


def _parse_timeout(s: str) -> float:
    try:
        v = float(s)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"timeout must be a number > 0, got {s!r}") from None
    if not math.isfinite(v) or v <= 0:
        raise argparse.ArgumentTypeError(
            f"timeout must be finite and > 0, got {s!r}")
    return v


def _open(args) -> CANBridge4:
    return CANBridge4.open(args.port, timeout=args.timeout)


def cmd_info(br, args):
    print(f"Device ID : 0x{br.device_id:04X} (CAN Bridge 4)")
    print(f"Version   : {br.version}")


def cmd_ports(br, args):
    from .constants import CAN_CLOCK_HZ
    for cfg in br.read_all_ports():
        fwd = ",".join(str(q) for q in sorted(cfg.forward_to)) or "-"
        common = (f"enabled={cfg.enabled} forward=[{fwd}] term={cfg.termination} "
                  f"remote_filter={cfg.remote_filter}")
        if cfg.baud_mode == BaudMode.EXPERT:
            # the bps field is stale in expert mode and bytes 4-5 hold BRP,
            # so busoff_ms would actually display the prescaler — show the
            # timing fields, the computed rate and the sample point instead
            tq = cfg.tseg1 + cfg.tseg2 + 1
            if cfg.brp > 0:
                rate = str(CAN_CLOCK_HZ // (cfg.brp * tq))
                sp = f"{(cfg.tseg1 + 1) / tq * 100:.1f}%"
            else:
                # unpack does not enforce BRP_RANGE: an externally written
                # or uninitialized record can hold brp=0 — display, not crash
                rate, sp = "N/A", "N/A"
            print(f"CAN{cfg.port}: mode=EXPERT brp={cfg.brp} tseg1={cfg.tseg1} "
                  f"tseg2={cfg.tseg2} sjw={cfg.sjw} rate={rate} "
                  f"sample={sp} {common}")
        else:
            print(f"CAN{cfg.port}: baud={cfg.baud} mode={cfg.baud_mode.name} "
                  f"{common} busoff_ms={cfg.busoff_ms}")


def cmd_set_port(br, args):
    cfg = br.read_port(args.channel)
    target_expert = (args.mode == "expert") if args.mode else (
        cfg.baud_mode == BaudMode.EXPERT)
    expert_flags = any(v is not None for v in
                       (args.brp, args.tseg1, args.tseg2, args.sjw))
    if target_expert:
        if args.baud is not None:
            raise ValueError(
                "--baud cannot be set in expert mode: the bps field is stale "
                "there; the rate comes from --brp/--tseg1/--tseg2")
        if args.busoff is not None:
            raise ValueError(
                "--busoff cannot be set in expert mode: bytes 4-5 hold BRP")
        if cfg.baud_mode != BaudMode.EXPERT and args.brp is None:
            raise ValueError(
                "switching to expert mode requires --brp (the preset bus-off "
                "value must not be inherited as the prescaler)")
        for name in ("brp", "tseg1", "tseg2", "sjw"):
            v = getattr(args, name)
            if v is not None:
                setattr(cfg, name, v)
        cfg.baud_mode = BaudMode.EXPERT
    else:
        if expert_flags:
            raise ValueError(
                "--brp/--tseg1/--tseg2/--sjw require expert mode (--mode expert)")
        if cfg.baud_mode == BaudMode.EXPERT and args.baud is None:
            raise ValueError(
                "switching expert->preset requires --baud (the stored bps "
                "field is stale in expert mode)")
        if cfg.baud_mode == BaudMode.EXPERT and args.busoff is None:
            raise ValueError(
                "switching expert->preset requires --busoff (bytes 4-5 held "
                "BRP; the unpacked bus-off value is the old prescaler)")
        if args.baud is not None:
            cfg.baud = args.baud
        if args.busoff is not None:
            cfg.busoff_ms = args.busoff
        cfg.baud_mode = BaudMode.PRESET
    if args.forward is not None:
        cfg.forward_to = _parse_ports(args.forward)
    if args.enable is not None:
        cfg.enabled = args.enable
    if args.term is not None:
        cfg.termination = args.term
    if args.remote_filter is not None:
        cfg.remote_filter = args.remote_filter
    br.write_port(cfg)
    print(f"CAN{cfg.port} updated and read-back verified.")


def cmd_filters(br, args):
    for i, r in enumerate(br.read_filters(args.channel, args.count)):
        if r.valid:
            print(f"[{i}] {r.id_type.name} id=0x{r.id:X} frame={r.frame_type.name} "
                  f"pass={r.pass_count}")


def cmd_set_filter(br, args):
    rule = FilterRule(valid=True, id_type=IdType[args.id_type],
                      frame_type=FrameType[args.frame], id=int(args.id, 0),
                      pass_count=args.pass_count)
    br.write_filter(args.channel, args.index, rule)
    print(f"CAN{args.channel} filter[{args.index}] written and verified.")


def cmd_remaps(br, args):
    for i, r in enumerate(br.read_remaps(args.channel, args.count)):
        if r.valid:
            src = "any" if r.src_port < 0 else f"CAN{r.src_port}"
            print(f"[{i}] src={r.src_id_type.name} 0x{r.src_id:X} -> "
                  f"0x{r.des_id:X} count={r.count} src_port={src} "
                  f"des_frame={r.des_frame.name}")


def cmd_set_remap(br, args):
    src_type = args.src_id_type or args.id_type
    des_type = args.des_id_type or args.id_type
    rule = RemapRule(valid=True, src_id_type=IdType[src_type],
                     des_id_type=IdType[des_type],
                     src_frame=FrameType[args.frame],
                     des_frame=DesFrame[args.des_frame],
                     src_id=int(args.src, 0), des_id=int(args.des, 0),
                     count=args.count, src_port=args.src_port)
    br.write_remap(args.channel, args.index, rule)
    print(f"CAN{args.channel} remap[{args.index}] written and verified.")


def cmd_diag(br, args):
    d = br.read_diagnostics(args.channel)
    print(f"CAN{d.port} diagnostics:")
    print(f"  baud            : {d.baud}")
    print(f"  status b0/b2/b3 : {d.status_b0:#04x} {d.status_b2:#04x} {d.status_b3:#04x}")
    print(f"  error b8/b9/b10 : {d.error_b8} {d.error_b9} {d.error_b10}")
    print(f"  packets a/b     : {d.packets_a} {d.packets_b}")
    print(f"  raw             : {d.raw.hex(' ')}")


def cmd_clear_diag(br, args):
    br.clear_diagnostics(args.channel)
    print(f"CAN{args.channel} diagnostic counters cleared.")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="canbridge4",
                                description="Configure and diagnose a CAN Bridge 4.")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    p.add_argument("--port", required=True, help="serial device, e.g. /dev/ttyACM0")
    p.add_argument("--timeout", type=_parse_timeout, default=1.0)
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("info", help="show device identity").set_defaults(fn=cmd_info)
    sub.add_parser("ports", help="show all port configs").set_defaults(fn=cmd_ports)

    sp = sub.add_parser("set-port", help="modify a port config")
    sp.add_argument("channel", type=_parse_channel)
    sp.add_argument("--baud", type=int)
    sp.add_argument("--forward", help="comma-separated destination ports, e.g. 1,2")
    sp.add_argument("--enable", type=_parse_bool)
    sp.add_argument("--term", type=_parse_bool)
    sp.add_argument("--remote-filter", dest="remote_filter",
                    type=_parse_bool)
    sp.add_argument("--busoff", type=int, help="Bus-Off recovery limit (ms), preset mode only")
    sp.add_argument("--mode", choices=["preset", "expert"],
                    help="baud mode; switching modes has explicit requirements")
    sp.add_argument("--brp", type=int, help="expert prescaler (1..1024)")
    sp.add_argument("--tseg1", type=int, help="expert TSEG1 (2..15)")
    sp.add_argument("--tseg2", type=int, help="expert TSEG2 (1..8)")
    sp.add_argument("--sjw", type=int, help="expert SJW (1..4)")
    sp.set_defaults(fn=cmd_set_port)

    for name, fn, helptext in (("filters", cmd_filters, "show filter rules"),
                               ("remaps", cmd_remaps, "show remap rules")):
        sp = sub.add_parser(name, help=helptext)
        sp.add_argument("channel", type=_parse_channel)
        sp.add_argument("--count", type=int, default=100)
        sp.set_defaults(fn=fn)

    sp = sub.add_parser("set-filter", help="write a filter rule")
    sp.add_argument("channel", type=_parse_channel)
    sp.add_argument("index", type=int)
    sp.add_argument("--id", required=True, help="CAN ID, e.g. 0x18FF50E5")
    sp.add_argument("--id-type", default="EXTENDED", choices=[e.name for e in IdType])
    sp.add_argument("--frame", default="DATA", choices=[e.name for e in FrameType])
    sp.add_argument("--pass-count", type=int, default=1)
    sp.set_defaults(fn=cmd_set_filter)

    sp = sub.add_parser("set-remap", help="write a remap rule")
    sp.add_argument("channel", type=_parse_channel)
    sp.add_argument("index", type=int)
    sp.add_argument("--src", required=True)
    sp.add_argument("--des", required=True)
    sp.add_argument("--count", type=int, default=1)
    sp.add_argument("--src-port", type=int, default=0)
    sp.add_argument("--id-type", default="EXTENDED", choices=[e.name for e in IdType],
                    help="shorthand setting BOTH ID types; overridden by "
                         "--src-id-type / --des-id-type")
    sp.add_argument("--src-id-type", choices=[e.name for e in IdType],
                    help="source ID type (overrides --id-type)")
    sp.add_argument("--des-id-type", choices=[e.name for e in IdType],
                    help="destination ID type (overrides --id-type)")
    sp.add_argument("--frame", default="DATA", choices=[e.name for e in FrameType])
    sp.add_argument("--des-frame", default="REMAINS_UNCHANGED",
                    choices=[e.name for e in DesFrame])
    sp.set_defaults(fn=cmd_set_remap)

    sp = sub.add_parser("diag", help="show port diagnostics")
    sp.add_argument("channel", type=_parse_channel)
    sp.set_defaults(fn=cmd_diag)

    sp = sub.add_parser("clear-diag", help="clear port diagnostic counters")
    sp.add_argument("channel", type=_parse_channel)
    sp.set_defaults(fn=cmd_clear_diag)
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        with _open(args) as br:
            args.fn(br, args)
    except (DeviceError, TransportError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except (ValueError, KeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"serial error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())