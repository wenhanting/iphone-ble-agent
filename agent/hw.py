#!/usr/bin/env python3
"""
ESP32-S3 BLE Composite HID (Mouse + Keyboard) Driver.
- Non-resetting serial open on macOS/Linux/Windows
- Natural curved Minimum-Jerk drag (NDRAG) for swipe gestures
- Constant-velocity calibrated tapping to avoid iOS pointer acceleration jump
- Universal Clipboard safe paste (auto-backup & restore host clipboard) + raw BLE typing
"""
from __future__ import annotations

import os
import platform
import random
import subprocess
import time
from typing import Iterable

import serial
from serial.tools import list_ports

VALID_DEVICE_NAMES = ("iPhone-BLE-Agent", "Tangui-iPhone-HID")


class HardwareError(RuntimeError):
    """Recoverable hardware or serial communication error."""


def choose_port(explicit: str | None = None) -> str:
    if explicit:
        return explicit
    env_port = os.getenv("BLE_AGENT_PORT")
    if env_port:
        return env_port
    ports = list(list_ports.comports())
    cands = []
    for p in ports:
        dev = p.device
        if platform.system() == "Darwin":
            if not dev.startswith("/dev/cu."):
                continue
            if "Bluetooth" in dev or "debug-console" in dev:
                continue
        if p.vid in (0x1A86, 0x10C4, 0x0403, 0x303A) or any(
            k in dev.lower() for k in ("usbmodem", "usbserial", "wchusb", "ttyusb", "ttyacm", "com")
        ):
            cands.append(dev)
    cands = sorted(set(cands))
    if not cands:
        raise HardwareError(
            "未检测到 ESP32-S3 串口。请确认数据线支持数据传输，且插在开发板标有 COM / TTL 的接口上。"
        )
    if len(cands) > 1:
        raise HardwareError(f"检测到多个串口 {cands}，请通过 --port 或 BLE_AGENT_PORT 指定目标开发板。")
    return cands[0]


def open_serial_no_reset(path: str) -> serial.Serial:
    """Open UART without triggering DTR/RTS hard reset on WCH/CH343 bridges."""
    port = serial.Serial(port=None, baudrate=115200, timeout=0.1, write_timeout=1.0)
    port.port = path
    if platform.system() == "Darwin":
        port.dtr = True
        port.rts = True
    try:
        port.open()
        port.reset_input_buffer()
        return port
    except Exception as exc:
        try:
            port.close()
        except Exception:
            pass
        raise HardwareError(f"打开串口失败 ({path}): {exc}") from exc


def parse_status(line: str) -> dict[str, str]:
    if not line.startswith("OK STATUS "):
        raise HardwareError(f"异常状态回执: {line}")
    out: dict[str, str] = {}
    for token in line.split()[2:]:
        if "=" in token:
            k, v = token.split("=", 1)
            out[k] = v
    return out


class BLEPhoneBoard:
    """Persistent serial session to the ESP32-S3 BLE Mouse + Keyboard controller."""

    def __init__(
        self,
        port_path: str | None = None,
        scale_x: float | None = None,
        scale_y: float | None = None,
        offset_x: float | None = None,
        offset_y: float | None = None,
    ):
        self.port_path = choose_port(port_path)
        self._port: serial.Serial | None = None
        self.cal_w = 390
        self.cal_h = 844
        self.cal_sx = 24
        self.cal_sy = 25
        # Default calibration for 646x1400 portrait stream with iOS AssistiveTouch ~75% sensitivity
        self.scale_x = float(scale_x or os.getenv("IPHONE_SCALE_X", "1.403"))
        self.scale_y = float(scale_y or os.getenv("IPHONE_SCALE_Y", "1.463"))
        self.offset_x = float(offset_x or os.getenv("IPHONE_OFFSET_X", "31.5"))
        self.offset_y = float(offset_y or os.getenv("IPHONE_OFFSET_Y", "37.0"))

    def __enter__(self) -> "BLEPhoneBoard":
        self._port = open_serial_no_reset(self.port_path)
        st = self.status()
        if st.get("name") not in VALID_DEVICE_NAMES:
            raise HardwareError(f"串口设备名称不匹配: {st.get('name')}")
        if st.get("ready") != "1":
            raise HardwareError(
                f"蓝牙鼠标通道未就绪 (connected={st.get('connected')}, ready={st.get('ready')})。"
                "请先在 iPhone 蓝牙设置中连接 iPhone-BLE-Agent 并开启辅助触控（小白点）。"
            )
        cal_parts = [int(x) for x in st.get("cal", "390,844,24,25,6").split(",")]
        self.cal_w, self.cal_h, self.cal_sx, self.cal_sy = cal_parts[:4]
        return self

    def __exit__(self, *_exc) -> None:
        if self._port is not None:
            try:
                self._port.close()
            finally:
                self._port = None

    def send(self, line: str, timeout: float = 12.0) -> str:
        if self._port is None:
            raise HardwareError("串口未打开。")
        cmd = line.split()[0].upper()
        expected = ["OK", "PONG" if cmd == "PING" else cmd]
        payload = (line + "\n").encode("ascii")
        if self._port.write(payload) != len(payload):
            raise HardwareError("串口写入不完整，未自动重发。")
        deadline = time.monotonic() + timeout
        buf = b""
        while time.monotonic() < deadline:
            buf += self._port.readline()
            if len(buf) > 2048:
                raise HardwareError("串口回执超长。")
            if not buf.endswith(b"\n"):
                continue
            reply = buf.decode("ascii", "replace").strip()
            buf = b""
            fields = reply.split()
            if fields[:1] == ["ERR"]:
                raise HardwareError(f"板子拒绝命令 `{cmd}`: {reply}")
            if fields[:2] == expected:
                return reply
        raise HardwareError(f"命令 `{cmd}` 超时未收到回执。")

    def status(self) -> dict[str, str]:
        try:
            return parse_status(self.send("STATUS", timeout=2.0))
        except HardwareError:
            return parse_status(self.send("STATUS", timeout=4.0))

    def kb_ready(self) -> bool:
        return self.status().get("kb_sub") == "1"

    def px_to_hid(self, px: float, py: float, img_w: int = 646, img_h: int = 1400) -> tuple[int, int]:
        sx_px = px * 646.0 / img_w
        sy_px = py * 1400.0 / img_h
        lx = max(0.0, (sx_px - self.offset_x) / self.scale_x)
        ly = max(0.0, (sy_px - self.offset_y) / self.scale_y)
        return round(lx * self.cal_sx / 100.0), round(ly * self.cal_sy / 100.0)

    def px_to_logic(self, px: float, py: float, img_w: int = 646, img_h: int = 1400) -> tuple[int, int]:
        sx_px = px * 646.0 / img_w
        sy_px = py * 1400.0 / img_h
        lx = max(0, min(self.cal_w - 1, round((sx_px - self.offset_x) / self.scale_x)))
        ly = max(0, min(self.cal_h - 1, round((sy_px - self.offset_y) / self.scale_y)))
        return lx, ly

    def tap_pixel(self, px: float, py: float, img_w: int = 646, img_h: int = 1400) -> dict:
        t0 = time.monotonic()
        hx, hy = self.px_to_hid(px, py, img_w, img_h)
        lx, ly = self.px_to_logic(px, py, img_w, img_h)
        rem_x = hx - round(lx * self.cal_sx / 100.0)
        rem_y = hy - round(ly * self.cal_sy / 100.0)
        if rem_x == 0 and rem_y == 0:
            reply = self.send(f"TAP {lx} {ly}")
        else:
            self.send(f"GOTO {lx} {ly}")
            self.send(f"MOVE {rem_x} {rem_y}")
            reply = self.send("CLICK")
        return {
            "pixel": (round(px), round(py)),
            "hid": (hx, hy),
            "elapsed_s": round(time.monotonic() - t0, 3),
            "reply": reply,
        }

    def smooth_swipe(self, direction: str = "up") -> dict:
        """Curved Minimum-Jerk swipe with anchored start point (zero cumulative drift)."""
        t0 = time.monotonic()
        start_x = random.randint(int(self.cal_w * 0.35), int(self.cal_w * 0.62))
        if direction == "up":
            start_y = random.randint(int(self.cal_h * 0.72), int(self.cal_h * 0.78))
            dy_hid = -random.randint(145, 175)
            dx_hid = random.randint(-7, 7)
        elif direction == "down":
            start_y = random.randint(int(self.cal_h * 0.20), int(self.cal_h * 0.27))
            dy_hid = random.randint(145, 175)
            dx_hid = random.randint(-7, 7)
        elif direction == "left":
            start_x = random.randint(int(self.cal_w * 0.76), int(self.cal_w * 0.84))
            start_y = random.randint(int(self.cal_h * 0.45), int(self.cal_h * 0.58))
            dx_hid = -random.randint(72, 92)
            dy_hid = random.randint(-6, 6)
        elif direction == "right":
            start_x = random.randint(int(self.cal_w * 0.16), int(self.cal_w * 0.24))
            start_y = random.randint(int(self.cal_h * 0.45), int(self.cal_h * 0.58))
            dx_hid = random.randint(72, 92)
            dy_hid = random.randint(-6, 6)
        else:
            raise HardwareError(f"不支持的滑动方向: {direction}")

        duration_ms = random.randint(230, 300)
        self.send(f"GOTO {start_x} {start_y}")
        st = self.status()
        epoch, actions = int(st["epoch"]), int(st["actions"])
        fw = int(st.get("fw", "1"))
        if fw >= 2:
            curve = random.choice([-1, 1]) * random.randint(3, 9)
            reply = self.send(f"NDRAG {dx_hid} {dy_hid} {duration_ms} {curve} {epoch} {actions}")
        else:
            reply = self.send(f"DRAG {dx_hid} {dy_hid} {duration_ms} {epoch} {actions}")
        return {
            "direction": direction,
            "drag_hid": (dx_hid, dy_hid),
            "duration_ms": duration_ms,
            "elapsed_s": round(time.monotonic() - t0, 3),
            "reply": reply,
        }

    def press_key(self, mod: int, keycode: int) -> str:
        return self.send(f"KEY {int(mod)} {int(keycode)}", timeout=5.0)

    def enter(self) -> str:
        return self.press_key(0, 40)

    def clear_line(self) -> None:
        self.press_key(8, 42)
        time.sleep(0.15)
        self.press_key(8, 42)

    def type_ascii(self, text: str) -> str:
        clean = "".join(ch for ch in text if 32 <= ord(ch) <= 126)
        if not clean:
            raise HardwareError("没有可输入的 ASCII 字符。")
        return self.send(f"TYPE {clean}", timeout=15.0)

    def paste_universal_clipboard(self, text: str, wait_sync_s: float = 0.9) -> str:
        """
        macOS-only convenience: briefly syncs text via Apple Universal Clipboard,
        triggers physical BLE Cmd+V on iPhone, then immediately restores Mac clipboard.
        """
        if platform.system() != "Darwin":
            raise HardwareError("通用剪贴板仅支持 macOS + iPhone 同 Apple ID；非 macOS 请改用 type_ascii 敲拼音。")
        old_clip = None
        try:
            old_clip = subprocess.run(["pbpaste"], capture_output=True, timeout=2).stdout
        except Exception:
            old_clip = None
        try:
            subprocess.run(["pbcopy"], input=text.encode("utf-8"), check=True, timeout=2)
            time.sleep(wait_sync_s)
            reply = self.press_key(8, 25)  # Cmd+V
            time.sleep(0.25)
            return reply
        finally:
            if old_clip is not None:
                try:
                    subprocess.run(["pbcopy"], input=old_clip, check=False, timeout=2)
                except Exception:
                    pass
