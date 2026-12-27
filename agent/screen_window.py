#!/usr/bin/env python3
"""
Open-source iPhone screen window launcher for macOS.
Supports three zero-conflict display modes:
  1. quicktime : Native macOS QuickTime Player USB screen mirror (zero install, lowest latency)
  2. mirroring : Native macOS 15+ iPhone Mirroring app (wireless, same Apple ID)
  3. airplay   : Standalone wireless AirPlay receiver window via open-source UxPlay
                 (works with any iPhone on the same Wi-Fi, no GPL binary bundled in this MIT repo)
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

from screen import AUTO_WINDOW_KEYWORDS, _find_macos_window_id

REPO_ROOT = Path(__file__).resolve().parent.parent
LOCAL_UXPLAY_DIR = REPO_ROOT / ".uxplay"
LOCAL_UXPLAY_BIN = LOCAL_UXPLAY_DIR / "build" / "uxplay"


def find_uxplay() -> Path | None:
    if LOCAL_UXPLAY_BIN.is_file() and os.access(LOCAL_UXPLAY_BIN, os.X_OK):
        return LOCAL_UXPLAY_BIN
    found = shutil.which("uxplay")
    if found:
        return Path(found)
    for cand in (Path("/opt/homebrew/bin/uxplay"), Path("/usr/local/bin/uxplay")):
        if cand.is_file() and os.access(cand, os.X_OK):
            return cand
    return None


def detect_active_windows() -> dict[str, int]:
    found: dict[str, int] = {}
    if platform.system() != "Darwin":
        return found
    for kw in AUTO_WINDOW_KEYWORDS:
        wid = _find_macos_window_id(kw)
        if wid is not None:
            found[kw] = wid
    return found


def launch_quicktime() -> int:
    script = (
        'tell application "QuickTime Player"\n'
        "  activate\n"
        "  new movie recording\n"
        "end tell\n"
    )
    proc = subprocess.run(["osascript", "-e", script])
    if proc.returncode == 0:
        print(
            "OK: 已打开 QuickTime Player「新建影片录制」。\n"
            "请在录制窗口里点击红色录制按钮右侧的「向下小箭头 v」，选择你的 iPhone 即可实时显示画面（无需按录制）。"
        )
    return proc.returncode


def launch_mirroring() -> int:
    app = Path("/System/Applications/iPhone Mirroring.app")
    if not app.exists():
        print("ERROR: 未找到系统自带的 iPhone Mirroring.app（需要 macOS 15 Sequoia 及以上）。", file=sys.stderr)
        return 1
    proc = subprocess.run(["open", "-a", "iPhone Mirroring"])
    if proc.returncode == 0:
        print("OK: 已唤起系统「iPhone 镜像」小窗，请解锁确认画面出现。")
    return proc.returncode


def build_uxplay_from_source() -> Path:
    if shutil.which("brew") is None:
        raise RuntimeError("未检测到 Homebrew，请先安装 Homebrew (https://brew.sh) 或改用 --mode quicktime。")
    deps = ["cmake", "pkg-config", "openssl@3", "libplist", "gstreamer"]
    print(f"==> Installing UxPlay build dependencies via Homebrew: {' '.join(deps)}")
    subprocess.run(["brew", "install", *deps], check=True)

    if not LOCAL_UXPLAY_DIR.exists():
        print("==> Cloning upstream open-source UxPlay (https://github.com/FDH2/UxPlay.git)...")
        subprocess.run(
            ["git", "clone", "--depth", "1", "https://github.com/FDH2/UxPlay.git", str(LOCAL_UXPLAY_DIR)],
            check=True,
        )
    build_dir = LOCAL_UXPLAY_DIR / "build"
    build_dir.mkdir(parents=True, exist_ok=True)

    brew_prefix = subprocess.check_output(["brew", "--prefix"], text=True).strip()
    env = os.environ.copy()
    env["PKG_CONFIG_PATH"] = ":".join(
        filter(
            None,
            [
                f"{brew_prefix}/opt/openssl@3/lib/pkgconfig",
                f"{brew_prefix}/lib/pkgconfig",
                env.get("PKG_CONFIG_PATH", ""),
            ],
        )
    )
    print("==> Configuring and building UxPlay locally...")
    subprocess.run(["cmake", ".."], cwd=build_dir, env=env, check=True)
    subprocess.run(["cmake", "--build", ".", "-j"], cwd=build_dir, env=env, check=True)
    if not LOCAL_UXPLAY_BIN.is_file():
        raise RuntimeError(f"编译完成但未找到二进制文件: {LOCAL_UXPLAY_BIN}")
    return LOCAL_UXPLAY_BIN


def launch_airplay(name: str, build_if_missing: bool) -> int:
    ux = find_uxplay()
    if ux is None:
        if not build_if_missing:
            print(
                "未检测到已安装的开源 AirPlay 接收端 uxplay。\n"
                "你有两种选择：\n"
                "  A) 零安装有线投屏（推荐最稳）：python agent/screen_window.py --mode quicktime\n"
                "  B) 自动从官方源码编译开源无线投屏小窗：python agent/screen_window.py --mode airplay --build-uxplay",
                file=sys.stderr,
            )
            return 2
        try:
            ux = build_uxplay_from_source()
        except Exception as exc:
            print(f"ERROR: 编译 UxPlay 失败: {exc}", file=sys.stderr)
            return 1

    cmd = [str(ux), "-n", name, "-nh", "-as", "0", "-p", "0"]
    print(f"==> Starting wireless AirPlay window: {' '.join(cmd)}")
    print(f"请在 iPhone 右上角下滑打开「控制中心 -> 屏幕镜像」，选择「{name}」即可无线投出小窗。")
    print("按 Ctrl+C 退出无线投屏小窗。")
    try:
        return subprocess.run(cmd).returncode
    except KeyboardInterrupt:
        return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Launch or check an iPhone screen mirror window on macOS")
    ap.add_argument(
        "--mode",
        choices=("quicktime", "mirroring", "airplay"),
        default="quicktime",
        help="Mirroring mode: quicktime (USB, zero install), mirroring (macOS 15+), airplay (wireless UxPlay)",
    )
    ap.add_argument("--name", default=None, help="AirPlay receiver name for --mode airplay (defaults to slot-based name)")
    ap.add_argument("--slot", type=int, default=1, help="Multi-phone slot number (1=iPhone-BLE-Screen, 2=iPhone-BLE-Screen-2)")
    ap.add_argument("--build-uxplay", action="store_true", help="Clone & build open-source UxPlay locally if missing")
    ap.add_argument("--check", action="store_true", help="Check active visible mirror windows and print JSON")
    args = ap.parse_args()

    if args.check:
        info = {
            "platform": platform.system(),
            "active_windows": detect_active_windows(),
            "uxplay_bin": str(find_uxplay() or ""),
        }
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return 0

    if platform.system() != "Darwin":
        print(
            "ERROR: 当前系统不是 macOS。投屏小窗与自动截屏目前仅支持 macOS；"
            "Windows/Linux 用户仍可使用 agent/flash.py 刷固件和 agent/remote_cli.py 蓝牙操控手机。",
            file=sys.stderr,
        )
        return 1

    if args.mode == "quicktime":
        return launch_quicktime()
    if args.mode == "mirroring":
        return launch_mirroring()
    effective_name = args.name or ("iPhone-BLE-Screen" if args.slot == 1 else f"iPhone-BLE-Screen-{args.slot}")
    return launch_airplay(effective_name, args.build_uxplay)


if __name__ == "__main__":
    raise SystemExit(main())
