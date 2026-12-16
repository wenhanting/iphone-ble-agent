#!/usr/bin/env python3
"""
Universal Cross-App iPhone Physical Agent.
Pipeline: Screen Capture -> Set-of-Mark Grid + Local OCR -> Any OpenAI-Compatible VLM -> ESP32-S3 BLE HID.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

import cv2 as cv
import numpy as np

from hw import BLEPhoneBoard, HardwareError
from ocr import PageText, run_ocr
from screen import grab_screen


def load_dotenv(path: Path) -> None:
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def draw_som_overlay(img: np.ndarray, page: PageText) -> tuple[np.ndarray, list[dict]]:
    """Draw Set-of-Mark OCR boxes and a 100px coordinate ruler grid onto the screenshot."""
    vis = img.copy()
    h, w = vis.shape[:2]

    for gx in range(100, w, 100):
        cv.line(vis, (gx, 0), (gx, h), (180, 180, 180), 1)
        cv.putText(vis, str(gx), (gx + 2, 26), cv.FONT_HERSHEY_SIMPLEX, 0.55, (0, 220, 255), 2)
    for gy in range(100, h, 100):
        cv.line(vis, (0, gy), (w, gy), (180, 180, 180), 1)
        cv.putText(vis, str(gy), (4, gy - 4), cv.FONT_HERSHEY_SIMPLEX, 0.55, (0, 220, 255), 2)

    elements: list[dict] = []
    idx = 0
    for b in page.boxes:
        if b.confidence < 0.38 or b.y < 55:
            continue
        idx += 1
        x1 = max(0, round(b.x - b.w / 2))
        y1 = max(0, round(b.y - b.h / 2))
        x2 = min(w - 1, round(b.x + b.w / 2))
        y2 = min(h - 1, round(b.y + b.h / 2))
        cv.rectangle(vis, (x1, y1), (x2, y2), (0, 220, 0), 1)
        tag = str(idx)
        cv.rectangle(vis, (x1, max(0, y1 - 18)), (x1 + 14 * len(tag) + 6, y1), (0, 0, 0), -1)
        cv.putText(vis, tag, (x1 + 3, max(13, y1 - 4)), cv.FONT_HERSHEY_SIMPLEX, 0.48, (0, 255, 120), 1)
        elements.append({
            "id": idx,
            "text": b.text,
            "cx": round(b.x),
            "cy": round(b.y),
        })
        if idx >= 60:
            break

    small = cv.resize(vis, (max(320, w // 2), max(560, h // 2)), interpolation=cv.INTER_AREA)
    return small, elements


def call_vlm_openai_compatible(
    goal: str,
    som_img: np.ndarray,
    orig_size: tuple[int, int],
    elements: list[dict],
    history: list[dict],
    step_num: int,
    max_steps: int,
) -> dict:
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise HardwareError("请先在 .env 中设置 OPENAI_API_KEY（支持任意 OpenAI 兼容视觉大模型）。")
    base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.getenv("VLM_MODEL", "gpt-4o")

    ok, jpg = cv.imencode(".jpg", som_img, [cv.IMWRITE_JPEG_QUALITY, 82])
    if not ok:
        raise HardwareError("图像编码失败。")
    b64 = base64.b64encode(jpg.tobytes()).decode("ascii")
    w, h = orig_size

    sys_prompt = (
        "You are a universal iPhone physical controller agent operating via ESP32-S3 BLE Mouse + Keyboard.\n"
        f"The original screen resolution is {w}x{h}. Yellow grid numbers mark coordinates in {w}x{h} space.\n"
        "Return ONLY a strict JSON object with keys:\n"
        "thought (string), action (one of: tap_id, tap_xy, swipe, type_text, clear_input, go_home, wait, done, ask_user), "
        "id (int), dx (int), dy (int), x (int), y (int), direction (up|down|left|right|none), "
        "text (string), press_enter (bool), summary (string).\n"
        "Rules:\n"
        "1. Prefer tap_id for labeled items; for iOS Home Screen app icons whose text is below the icon, set dy=-52.\n"
        "2. Use tap_xy with grid coordinates for unlabeled icons (search, back, close, etc.).\n"
        "3. Safety gate: NEVER execute payments, password/OTP entry, account deletion, or public comment/message posting "
        "without stopping with action='ask_user' first.\n"
        "4. Stop with action='done' as soon as the user's goal is achieved."
    )
    user_text = (
        f"Goal: {goal}\n"
        f"Step: {step_num}/{max_steps}\n"
        f"History: {json.dumps(history[-6:], ensure_ascii=False)}\n"
        f"OCR Elements ({w}x{h}): {json.dumps(elements[:45], ensure_ascii=False)}"
    )

    body = {
        "model": model,
        "temperature": 0.1,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": sys_prompt},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": user_text},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                ],
            },
        ],
    }

    req = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        raise HardwareError(f"VLM 接口返回 HTTP {exc.code}: {detail}") from exc
    except Exception as exc:
        raise HardwareError(f"VLM 接口请求失败: {exc}") from exc

    content = payload["choices"][0]["message"]["content"].strip()
    if content.startswith("```"):
        content = content.strip("`").removeprefix("json").strip()
    return json.loads(content)


def go_home_via_assist(board: BLEPhoneBoard, source: str | None) -> str:
    frame = grab_screen(source, board=board)
    for ax, ay in ((582, 260), (64, 220), (582, 1260)):
        board.tap_pixel(ax, ay, frame.width, frame.height)
        time.sleep(0.8)
        fm = grab_screen(source, board=board)
        pm = run_ocr(fm.jpeg, fm.width, fm.height)
        btns = [b for b in pm.boxes if "主屏幕" in b.text or "Home" in b.text]
        if btns:
            board.tap_pixel(btns[0].x, btns[0].y - 35, fm.width, fm.height)
            time.sleep(1.1)
            return f"Returned to Home via AssistiveTouch ({ax},{ay})"
    raise HardwareError("未能打开辅助触控菜单，请确保小白点停在屏幕边缘可见位置。")


def run_agent(goal: str, max_steps: int, port: str | None, source: str | None, log_dir: Path) -> int:
    run_dir = log_dir / time.strftime("run-%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    history: list[dict] = []

    print(f"🚀 iPhone-BLE-Agent started | Goal: {goal}")
    print(f"📁 Logs: {run_dir}\n")

    with BLEPhoneBoard(port_path=port) as board:
        for step in range(1, max_steps + 1):
            t0 = time.monotonic()
            frame = grab_screen(source, board=board)
            (run_dir / f"step_{step:02d}_raw.jpg").write_bytes(frame.jpeg)

            page = run_ocr(frame.jpeg, frame.width, frame.height)
            risk = page.has_popup_risk()
            if risk:
                print(f"🛑 [Step {step}] Safety brake triggered by popup {risk}. Waiting for human.")
                return 0

            som_img, elements = draw_som_overlay(frame.img, page)
            cv.imwrite(str(run_dir / f"step_{step:02d}_som.jpg"), som_img, [cv.IMWRITE_JPEG_QUALITY, 85])

            decision = call_vlm_openai_compatible(
                goal, som_img, (frame.width, frame.height), elements, history, step, max_steps
            )
            act = decision.get("action", "ask_user")
            thought = decision.get("thought", "")
            print(f"[Step {step}] action={act} | {thought}")

            if act == "done":
                print(f"\n✅ Done: {decision.get('summary', '')}")
                return 0
            if act == "ask_user":
                print(f"\n⏸️ Human confirmation required: {decision.get('summary') or thought}")
                return 0

            note = ""
            if act == "tap_id":
                elem = next((e for e in elements if e["id"] == decision.get("id")), None)
                if elem:
                    tx = max(10, min(frame.width - 10, elem["cx"] + int(decision.get("dx", 0))))
                    ty = max(10, min(frame.height - 10, elem["cy"] + int(decision.get("dy", 0))))
                    r = board.tap_pixel(tx, ty, frame.width, frame.height)
                    note = f"tap [{elem['id']}:{elem['text']}] ({tx},{ty}) in {r['elapsed_s']}s"
                    time.sleep(1.2)
            elif act == "tap_xy":
                tx = max(10, min(frame.width - 10, int(decision.get("x", 0))))
                ty = max(10, min(frame.height - 10, int(decision.get("y", 0))))
                r = board.tap_pixel(tx, ty, frame.width, frame.height)
                note = f"tap_xy ({tx},{ty}) in {r['elapsed_s']}s"
                time.sleep(1.2)
            elif act == "swipe":
                d = decision.get("direction", "up")
                r = board.smooth_swipe(d if d in ("up", "down", "left", "right") else "up")
                note = f"swipe {d} in {r['elapsed_s']}s"
                time.sleep(1.0)
            elif act == "type_text":
                txt = str(decision.get("text", ""))
                if not board.kb_ready():
                    raise HardwareError("蓝牙键盘通道未就绪 (kb_sub=0)。")
                if txt.isascii():
                    board.type_ascii(txt)
                else:
                    board.paste_universal_clipboard(txt)
                if decision.get("press_enter"):
                    time.sleep(0.3)
                    board.enter()
                note = f"type_text len={len(txt)} enter={bool(decision.get('press_enter'))}"
                time.sleep(1.3)
            elif act == "clear_input":
                board.clear_line()
                note = "cleared input"
            elif act == "go_home":
                note = go_home_via_assist(board, source)
            elif act == "wait":
                time.sleep(1.5)
                note = "waited 1.5s"

            print(f"   ↳ {note} ({round(time.monotonic() - t0, 2)}s)")
            history.append({"step": step, "action": act, "note": note, "thought": thought})

    print(f"\n⚠️ Reached max steps ({max_steps}).")
    return 0


def main() -> int:
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    parser = argparse.ArgumentParser(description="iPhone-BLE-Agent: Universal Cross-App Physical AI Controller")
    parser.add_argument("goal", help="Natural language task for your iPhone")
    parser.add_argument("--max-steps", type=int, default=12)
    parser.add_argument("--port", help="ESP32-S3 COM/TTL serial port")
    parser.add_argument("--screen", help="Screen source: window:<name> | sock:<path> | file:<path>")
    parser.add_argument("--logs", default="runs", help="Directory to save step screenshots")
    args = parser.parse_args()
    try:
        return run_agent(args.goal, args.max_steps, args.port, args.screen, Path(args.logs))
    except HardwareError as exc:
        print(f"ERROR: {exc}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
