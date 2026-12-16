#!/usr/bin/env python3
"""Optional local OCR accelerator (Apple Vision on macOS, graceful empty fallback elsewhere)."""
from __future__ import annotations

import json
import platform
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

DIR = Path(__file__).resolve().parent
SWIFT_SRC = DIR / "full_ocr.swift"
OCR_BIN = DIR / ".full_ocr_bin"

POPUP_GUARD_WORDS = {
    "允许粘贴", "粘贴", "付款", "支付", "输入密码", "面容 ID", "验证",
    "立即更新", "购买", "开通", "登录", "退出登录",
    "Allow Paste", "Pay", "Confirm Payment", "Password", "Sign In",
}


@dataclass
class TextBox:
    text: str
    x: float
    y: float
    w: float
    h: float
    confidence: float


@dataclass
class PageText:
    width: int
    height: int
    boxes: list[TextBox]

    def has_popup_risk(self) -> list[str]:
        hits = []
        for b in self.boxes:
            if b.confidence < 0.5:
                continue
            if self.height * 0.25 <= b.y <= self.height * 0.78 and b.text in POPUP_GUARD_WORDS:
                hits.append(b.text)
        return hits


def _ensure_ocr_bin() -> Path | None:
    if platform.system() != "Darwin":
        return None
    if OCR_BIN.is_file():
        return OCR_BIN
    if not SWIFT_SRC.is_file() or not shutil.which("swiftc"):
        return None
    subprocess.run(["swiftc", "-O", str(SWIFT_SRC), "-o", str(OCR_BIN)], check=True, timeout=30)
    return OCR_BIN


def run_ocr(jpeg_bytes: bytes, img_w: int, img_h: int) -> PageText:
    """Run local Apple Vision OCR on macOS; returns empty boxes on other platforms (pure VLM mode)."""
    binary = _ensure_ocr_bin()
    if binary is None:
        return PageText(width=img_w, height=img_h, boxes=[])
    proc = subprocess.run([str(binary)], input=jpeg_bytes, capture_output=True, check=True, timeout=12)
    data = json.loads(proc.stdout.decode("utf-8"))
    boxes = [
        TextBox(
            text=item["text"],
            x=float(item["x"]),
            y=float(item["y"]),
            w=float(item["w"]),
            h=float(item["h"]),
            confidence=float(item["confidence"]),
        )
        for item in data.get("items", [])
    ]
    return PageText(width=int(data["width"]), height=int(data["height"]), boxes=boxes)
