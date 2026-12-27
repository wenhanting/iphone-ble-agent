#!/usr/bin/env python3
"""
One-command ESP32-S3 v2.0 firmware flasher for CLI users and AI Agents.
Reads binary paths and offsets directly from docs/manifest.json (single source of truth),
flashes via esptool, and runs a post-flash serial STATUS handshake to verify fw=2.
"""
from __future__ import annotations

import argparse
import json
import platform
import subprocess
import sys
import time
from pathlib import Path

from serial.tools import list_ports

from hw import BLEPhoneBoard, HardwareError, choose_port

REPO_ROOT = Path(__file__).resolve().parent.parent
MANIFEST_PATH = REPO_ROOT / "docs" / "manifest.json"


def list_candidate_ports() -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for p in list_ports.comports():
        dev = p.device
        if platform.system() == "Darwin":
            if not dev.startswith("/dev/cu."):
                continue
            if "Bluetooth" in dev or "debug-console" in dev:
                continue
        likely = (
            p.vid in (0x1A86, 0x10C4, 0x0403, 0x303A)
            or any(k in dev.lower() for k in ("usbmodem", "usbserial", "wchusb", "ttyusb", "ttyacm", "com"))
        )
        out.append({
            "device": dev,
            "description": p.description or "",
            "vid": f"0x{p.vid:04x}" if p.vid is not None else "",
            "pid": f"0x{p.pid:04x}" if p.pid is not None else "",
            "likely_esp32": "yes" if likely else "no",
        })
    return out


def load_manifest_parts() -> tuple[str, list[tuple[int, Path]]]:
    if not MANIFEST_PATH.is_file():
        raise HardwareError(f"未找到固件清单文件: {MANIFEST_PATH}")
    data = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    version = str(data.get("version", "unknown"))
    builds = data.get("builds") or []
    esp32s3 = next((b for b in builds if str(b.get("chipFamily", "")).upper() == "ESP32-S3"), None)
    if not esp32s3:
        raise HardwareError("docs/manifest.json 中缺少 ESP32-S3 固件条目。")
    parts: list[tuple[int, Path]] = []
    for item in esp32s3.get("parts", []):
        offset = int(item["offset"])
        rel_path = str(item["path"])
        abs_path = (MANIFEST_PATH.parent / rel_path).resolve()
        if not abs_path.is_file():
            raise HardwareError(f"缺少预编译固件文件: {abs_path}")
        parts.append((offset, abs_path))
    if not parts:
        raise HardwareError("固件清单 parts 为空。")
    return version, parts


def _esptool_major_version() -> int:
    try:
        import esptool  # type: ignore

        ver = str(getattr(esptool, "__version__", "4"))
        return int(ver.split(".")[0])
    except Exception:
        return 5


def build_esptool_cmd(port: str, baud: int, parts: list[tuple[int, Path]]) -> list[str]:
    v5 = _esptool_major_version() >= 5
    cmd = [
        sys.executable,
        "-m",
        "esptool",
        "--chip",
        "esp32s3",
        "--port",
        port,
        "--baud",
        str(baud),
        "--before",
        "default-reset" if v5 else "default_reset",
        "--after",
        "hard-reset" if v5 else "hard_reset",
        "write-flash" if v5 else "write_flash",
        "-z",
        "--flash-mode" if v5 else "--flash_mode",
        "keep",
        "--flash-freq" if v5 else "--flash_freq",
        "keep",
        "--flash-size" if v5 else "--flash_size",
        "detect",
    ]
    for offset, path in parts:
        cmd.extend([hex(offset), str(path)])
    return cmd


def main() -> int:
    ap = argparse.ArgumentParser(description="One-command ESP32-S3 v2.1 firmware flasher (OTG + COM/TTL dual port)")
    ap.add_argument("--port", default=None, help="Explicit serial port (auto-detected if omitted)")
    ap.add_argument("--baud", type=int, default=460800, help="Flash baud rate (default: 460800)")
    ap.add_argument("--ble-name", default=None, help="Optional custom BLE name (3-24 chars [A-Za-z0-9_-]) for multi-phone setups")
    ap.add_argument("--list-ports", action="store_true", help="List detected serial ports as JSON and exit")
    ap.add_argument("--dry-run", action="store_true", help="Verify firmware files and print flash command without flashing")
    ap.add_argument("--no-verify", action="store_true", help="Skip post-flash serial STATUS handshake")
    args = ap.parse_args()

    if args.list_ports:
        print(json.dumps(list_candidate_ports(), ensure_ascii=False, indent=2))
        return 0

    try:
        version, parts = load_manifest_parts()
    except HardwareError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.dry_run:
        port = args.port or "<AUTO_DETECTED_PORT>"
        try:
            if not args.port:
                port = choose_port(None)
        except HardwareError:
            pass
        cmd = build_esptool_cmd(port, args.baud, parts)
        info = {
            "version": version,
            "port": port,
            "parts": [{"offset": hex(off), "path": str(p), "bytes": p.stat().st_size} for off, p in parts],
            "command": cmd,
        }
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return 0

    try:
        port = choose_port(args.port)
    except HardwareError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        print(
            "TIP: v2.1 起支持用支持数据传输的 Type-C 线插开发板的 COM / TTL 或 OTG 任意一口；"
            "若 Mac 用双头 Type-C 线识别不到串口，请换 USB-A 转 C 数据线 + 转接头/扩展坞。",
            file=sys.stderr,
        )
        return 2

    cmd = build_esptool_cmd(port, args.baud, parts)
    print(f"==> Flashing iPhone-BLE-Agent firmware v{version} to {port} (baud={args.baud})...")
    for off, p in parts:
        print(f"    {hex(off):>8}  {p.name} ({p.stat().st_size} bytes)")

    proc = subprocess.run(cmd)
    if proc.returncode != 0:
        print(
            "\nERROR: 烧录失败。常见原因：\n"
            "  1) 串口被其他终端/脚本占用；\n"
            "  2) 数据线不支持数据传输（仅充电线）；\n"
            "  3) 若仍无法握手，请按住板子 BOOT 键同时短按一下 RST 键进入下载模式后重试。",
            file=sys.stderr,
        )
        return proc.returncode

    if args.no_verify:
        print("OK: 烧录完成（已跳过串口验活）。")
        return 0

    print("==> Waiting 2.5s for ESP32-S3 reboot and verifying firmware handshake...")
    time.sleep(2.5)
    try:
        with BLEPhoneBoard(port_path=port) as board:
            st = board.status()
            if args.ble_name:
                print("NAME:", board.set_ble_name(args.ble_name))
        print("OK: 固件已成功烧录并握手通过:", json.dumps(st, ensure_ascii=False))
        target_name = args.ble_name or st.get("name", "iPhone-BLE-Agent")
        print(
            "下一步（需用户在 iPhone 上手动完成 2 步）：\n"
            "  1) 设置 -> 辅助功能 -> 触控 -> 辅助触控（小白点）开启，确认「执行触摸手势」已打开，跟踪灵敏度约 75%；\n"
            f"  2) 设置 -> 蓝牙 -> 配对「{target_name}」（如刚改名请先按一下板子 RST 键重启生效；蓝灯慢闪变绿灯常亮即就绪）。"
        )
        return 0
    except Exception as exc:
        print(f"WARN: 固件已写入，但重启后串口握手超时 ({exc})。请拔插数据线后运行 python agent/remote_cli.py status 复核。", file=sys.stderr)
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
