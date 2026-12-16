#!/usr/bin/env python3
"""Quick CLI & keyboard remote control to verify ESP32-S3 BLE Mouse + Keyboard right after flashing."""
from __future__ import annotations

import argparse
import sys

from hw import BLEPhoneBoard, HardwareError


def main() -> int:
    parser = argparse.ArgumentParser(
        description="iPhone-BLE-Agent CLI Remote",
        epilog="Examples:\n  python remote_cli.py status\n  python remote_cli.py swipe up\n  python remote_cli.py tap 320 700\n  python remote_cli.py type hello",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--port", help="Serial port (auto-detected if omitted)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status", help="Show BLE mouse + keyboard connection status")
    sub.add_parser("ping", help="Ping board & flash LED")
    p_sw = sub.add_parser("swipe", help="Natural curved swipe (up|down|left|right)")
    p_sw.add_argument("direction", choices=("up", "down", "left", "right"))
    p_tap = sub.add_parser("tap", help="Tap pixel (x y in 646x1400 space)")
    p_tap.add_argument("x", type=float)
    p_tap.add_argument("y", type=float)
    p_type = sub.add_parser("type", help="Type ASCII text via BLE keyboard")
    p_type.add_argument("text")
    p_paste = sub.add_parser("paste", help="Paste UTF-8 text via macOS Universal Clipboard + BLE Cmd+V")
    p_paste.add_argument("text")

    args = parser.parse_args()
    try:
        with BLEPhoneBoard(port_path=args.port) as board:
            if args.cmd == "status":
                print(board.status())
            elif args.cmd == "ping":
                print(board.send("PING"))
            elif args.cmd == "swipe":
                print(board.smooth_swipe(args.direction))
            elif args.cmd == "tap":
                print(board.tap_pixel(args.x, args.y))
            elif args.cmd == "type":
                print(board.type_ascii(args.text))
            elif args.cmd == "paste":
                print(board.paste_universal_clipboard(args.text))
    except HardwareError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
