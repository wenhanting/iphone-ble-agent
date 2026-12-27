#!/usr/bin/env python3
"""
ESP32-S3 BLE Composite HID (Mouse + Keyboard) Driver (v2.1).
- Dual-port serial support (OTG USB-JTAG + COM/TTL UART0) with non-resetting open
- Configurable BLE device names (multi-phone safe via NVS `NAME <label>`)
- Multi-resolution calibration presets (646x1400 modern & 788x1400 16:9 iPhones)
- Natural curved Minimum-Jerk drag (NDRAG) + reduced top-left HOME slamming
- Universal Clipboard safe paste (auto-backup & restore host clipboard) + raw BLE typing
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import platform
import random
import subprocess
import time

import serial
from serial.tools import list_ports

VALID_NAME_PREFIXES = ("iPhone-BLE-Agent", "Tangui-iPhone-HID")

# Built-in reference screen mapping presets (override with env vars or calibration JSON)
SCREEN_PRESETS: dict[str, dict[str, float]] = {
    "modern": {"ref_w": 646.0, "ref_h": 1400.0, "offset_x": 31.5, "offset_y": 37.0, "scale_x": 1.403, "scale_y": 1.463},
    "classic16x9": {"ref_w": 788.0, "ref_h": 1400.0, "offset_x": -6.3, "offset_y": -16.45, "scale_x": 1.973, "scale_y": 2.053},
}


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
        *,
        slot: int = 1,
        expected_name: str | None = None,
        preset: str = "modern",
        calibration_file: str | Path | None = None,
        ref_w: float | None = None,
        ref_h: float | None = None,
    ):
        self.slot = int(slot)
        if self.slot < 1:
            raise HardwareError(f"Invalid slot: {slot}")
        if self.slot > 1 and not port_path and not os.getenv("BLE_AGENT_PORT"):
            raise HardwareError(
                f"Slot {self.slot} requires an explicit --port / port_path to prevent touching Slot 1."
            )
        self.port_path = choose_port(port_path)
        self.expected_name = expected_name
        self._port: serial.Serial | None = None
        self.cal_w = 390
        self.cal_h = 844
        self.cal_sx = 24
        self.cal_sy = 25
        # Relative cursor tracking reduces repetitive HOME corner slams
        self._cursor_xy: tuple[int, int] | None = None
        self._rel_moves = 0

        base = dict(SCREEN_PRESETS.get(preset, SCREEN_PRESETS["modern"]))
        if calibration_file is not None:
            data = json.loads(Path(calibration_file).read_text(encoding="utf-8"))
            px_map = data.get("px_map", data)
            for k in ("ref_w", "ref_h", "offset_x", "offset_y", "scale_x", "scale_y"):
                if k in px_map:
                    base[k] = float(px_map[k])

        self.ref_w = float(ref_w or os.getenv("IPHONE_REF_W", str(base["ref_w"])))
        self.ref_h = float(ref_h or os.getenv("IPHONE_REF_H", str(base["ref_h"])))
        self.scale_x = float(scale_x if scale_x is not None else os.getenv("IPHONE_SCALE_X", str(base["scale_x"])))
        self.scale_y = float(scale_y if scale_y is not None else os.getenv("IPHONE_SCALE_Y", str(base["scale_y"])))
        self.offset_x = float(offset_x if offset_x is not None else os.getenv("IPHONE_OFFSET_X", str(base["offset_x"])))
        self.offset_y = float(offset_y if offset_y is not None else os.getenv("IPHONE_OFFSET_Y", str(base["offset_y"])))

    def __enter__(self) -> "BLEPhoneBoard":
        self._port = open_serial_no_reset(self.port_path)
        st = self.status()
        dev_name = st.get("name", "")
        if self.expected_name:
            if dev_name != self.expected_name:
                raise HardwareError(f"串口设备名称不匹配: got={dev_name!r}, expected={self.expected_name!r}")
        elif not dev_name.startswith(VALID_NAME_PREFIXES):
            raise HardwareError(f"串口设备名称不匹配: {dev_name!r}")
        if st.get("ready") != "1":
            raise HardwareError(
                f"蓝牙鼠标通道未就绪 (connected={st.get('connected')}, ready={st.get('ready')})。"
                "请先在 iPhone 蓝牙设置中连接设备并开启辅助触控（小白点）。"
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

    def set_ble_name(self, name: str) -> str:
        """Persist a custom BLE advertising name (3-24 chars [A-Za-z0-9_-]); reboot board to apply."""
        return self.send(f"NAME {name}", timeout=3.0)

    def px_to_hid(self, px: float, py: float, img_w: int | None = None, img_h: int | None = None) -> tuple[int, int]:
        w = float(img_w) if img_w is not None else self.ref_w
        h = float(img_h) if img_h is not None else self.ref_h
        sx_px = px * self.ref_w / w
        sy_px = py * self.ref_h / h
        lx = max(0.0, (sx_px - self.offset_x) / self.scale_x)
        ly = max(0.0, (sy_px - self.offset_y) / self.scale_y)
        return round(lx * self.cal_sx / 100.0), round(ly * self.cal_sy / 100.0)

    def px_to_logic(self, px: float, py: float, img_w: int | None = None, img_h: int | None = None) -> tuple[int, int]:
        w = float(img_w) if img_w is not None else self.ref_w
        h = float(img_h) if img_h is not None else self.ref_h
        sx_px = px * self.ref_w / w
        sy_px = py * self.ref_h / h
        lx = max(0, min(self.cal_w - 1, round((sx_px - self.offset_x) / self.scale_x)))
        ly = max(0, min(self.cal_h - 1, round((sy_px - self.offset_y) / self.scale_y)))
        return lx, ly

    def goto_logic(self, lx: int, ly: int, force_home: bool = False) -> None:
        """Move to logical (lx, ly); uses relative moves for up to 3 consecutive hops to avoid repetitive HOME slams."""
        lx = max(2, min(self.cal_w - 3, int(lx)))
        ly = max(2, min(self.cal_h - 3, int(ly)))
        if force_home or self._cursor_xy is None or self._rel_moves >= 3:
            self.send(f"GOTO {lx} {ly}")
            self._rel_moves = 0
        else:
            ox, oy = self._cursor_xy
            dx_hid = round((lx - ox) * self.cal_sx / 100.0)
            dy_hid = round((ly - oy) * self.cal_sy / 100.0)
            if dx_hid == 0 and dy_hid == 0:
                self.send("MOVE 1 0")
            else:
                self.send(f"MOVE {dx_hid} {dy_hid}")
            self._rel_moves += 1
        self._cursor_xy = (lx, ly)

    def tap_pixel(
        self,
        px: float,
        py: float,
        img_w: int | None = None,
        img_h: int | None = None,
        *,
        jitter_px: int = 0,
        force_home: bool = False,
    ) -> dict:
        t0 = time.monotonic()
        if jitter_px > 0:
            px = px + random.randint(-jitter_px, jitter_px)
            py = py + random.randint(-jitter_px, jitter_px)
        hx, hy = self.px_to_hid(px, py, img_w, img_h)
        lx, ly = self.px_to_logic(px, py, img_w, img_h)
        rem_x = hx - round(lx * self.cal_sx / 100.0)
        rem_y = hy - round(ly * self.cal_sy / 100.0)
        if rem_x == 0 and rem_y == 0 and force_home:
            reply = self.send(f"TAP {lx} {ly}")
            self._cursor_xy = (lx, ly)
            self._rel_moves = 0
        else:
            self.goto_logic(lx, ly, force_home=force_home)
            if rem_x != 0 or rem_y != 0:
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
        self.goto_logic(start_x, start_y, force_home=True)
        st = self.status()
        epoch, actions = int(st["epoch"]), int(st["actions"])
        fw = int(st.get("fw", "1"))
        if fw >= 2:
            curve = random.choice([-1, 1]) * random.randint(3, 9)
            reply = self.send(f"NDRAG {dx_hid} {dy_hid} {duration_ms} {curve} {epoch} {actions}")
        else:
            reply = self.send(f"DRAG {dx_hid} {dy_hid} {duration_ms} {epoch} {actions}")
        self._cursor_xy = (
            max(40, min(self.cal_w - 40, start_x + round(dx_hid * 100.0 / self.cal_sx))),
            max(80, min(self.cal_h - 80, start_y + round(dy_hid * 100.0 / self.cal_sy))),
        )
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
