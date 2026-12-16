#!/usr/bin/env python3
"""
Pluggable iPhone screen capture layer.
Supports:
  1. Unix socket MJPEG frame stream (e.g., local AirPlay receiver)
  2. macOS window capture by window title / owner (QuickTime Player, UxPlay, iPhone Mirroring)
  3. Static image file (for offline testing / CI)
"""
from __future__ import annotations

import os
import platform
import socket
import struct
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

import cv2 as cv
import numpy as np

from hw import BLEPhoneBoard, HardwareError


@dataclass
class Frame:
    seq: int
    jpeg: bytes
    img: np.ndarray
    ts: float

    @property
    def width(self) -> int:
        return int(self.img.shape[1])

    @property
    def height(self) -> int:
        return int(self.img.shape[0])


def _find_macos_window_id(keyword: str) -> int | None:
    """Locate a visible macOS window ID matching title or app owner using CoreGraphics via Swift."""
    swift_code = r'''
import CoreGraphics
import Foundation
let kw = CommandLine.arguments.count > 1 ? CommandLine.arguments[1].lowercased() : ""
let opts: CGWindowListOption = [.optionOnScreenOnly, .excludeDesktopElements]
if let list = CGWindowListCopyWindowInfo(opts, kCGNullWindowID) as? [[String: Any]] {
    for w in list {
        let owner = (w[kCGWindowOwnerName as String] as? String ?? "").lowercased()
        let name = (w[kCGWindowName as String] as? String ?? "").lowercased()
        let layer = w[kCGWindowLayer as String] as? Int ?? 99
        if layer == 0 && (owner.contains(kw) || name.contains(kw)) {
            if let num = w[kCGWindowNumber as String] as? Int {
                print(num)
                exit(0)
            }
        }
    }
}
exit(1)
'''
    proc = subprocess.run(["swift", "-", keyword], input=swift_code, capture_output=True, text=True, timeout=10)
    if proc.returncode == 0 and proc.stdout.strip().isdigit():
        return int(proc.stdout.strip())
    return None


def capture_from_socket(sock_path: str, timeout: float = 2.5, board: BLEPhoneBoard | None = None) -> Frame:
    p = Path(sock_path)
    if not p.exists():
        raise HardwareError(f"未找到画面 Socket: {sock_path}")
    deadline = time.monotonic() + timeout
    nudged = False
    while time.monotonic() < deadline:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(1.0)
        try:
            s.connect(str(p))
            buf = bytearray()
            while True:
                chunk = s.recv(65536)
                if not chunk:
                    break
                buf.extend(chunk)
        finally:
            s.close()
        if len(buf) > 24:
            seq = struct.unpack("!Q", buf[16:24])[0]
            jpeg = bytes(buf[24:])
            img = cv.imdecode(np.frombuffer(jpeg, dtype=np.uint8), cv.IMREAD_COLOR)
            if img is not None:
                return Frame(seq=seq, jpeg=jpeg, img=img, ts=time.monotonic())
        if board is not None and not nudged:
            try:
                board.send("MOVE 1 0", timeout=2.5)
                nudged = True
            except Exception:
                pass
        time.sleep(0.15)
    raise HardwareError("等待画面超时，请确认手机处于解锁亮屏且投屏已连接。")


def capture_from_macos_window(window_keyword: str) -> Frame:
    if platform.system() != "Darwin":
        raise HardwareError("窗口截屏模式目前仅支持 macOS；其他系统请通过 --screen-sock 接入画面流。")
    wid = _find_macos_window_id(window_keyword)
    if wid is None:
        raise HardwareError(f"未找到包含「{window_keyword}」的可见窗口（可先打开 QuickTime 影片录制或投屏小窗）。")
    with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as f:
        tmp = Path(f.name)
    try:
        subprocess.run(["screencapture", "-x", "-o", "-l", str(wid), "-t", "jpg", str(tmp)], check=True, timeout=5)
        jpeg = tmp.read_bytes()
        img = cv.imdecode(np.frombuffer(jpeg, dtype=np.uint8), cv.IMREAD_COLOR)
        if img is None:
            raise HardwareError("窗口截屏解码失败。")
        return Frame(seq=int(time.time() * 1000), jpeg=jpeg, img=img, ts=time.monotonic())
    finally:
        tmp.unlink(missing_ok=True)


def grab_screen(
    source: str | None = None,
    board: BLEPhoneBoard | None = None,
) -> Frame:
    """
    Resolve screen source from argument or SCREEN_SOURCE env:
      - `sock:/path/to/frame.sock`
      - `window:QuickTime Player` (or `window:UxPlay`)
      - `file:/path/to/test.jpg`
    """
    spec = source or os.getenv("SCREEN_SOURCE", "window:QuickTime Player")
    if spec.startswith("sock:"):
        return capture_from_socket(spec[5:], board=board)
    if spec.startswith("window:"):
        return capture_from_macos_window(spec[7:])
    if spec.startswith("file:"):
        p = Path(spec[5:])
        jpeg = p.read_bytes()
        img = cv.imdecode(np.frombuffer(jpeg, dtype=np.uint8), cv.IMREAD_COLOR)
        return Frame(seq=1, jpeg=jpeg, img=img, ts=time.monotonic())
    raise HardwareError(f"未知 SCREEN_SOURCE 格式: {spec}（支持 sock: / window: / file:）")
