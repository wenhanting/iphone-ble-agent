<p align="center">
  <img src="docs/assets/hero-banner.jpg" alt="iPhone-BLE-Agent — Turn a $5 ESP32-S3 into AI's Hand" width="100%">
</p>

# iPhone-BLE-Agent

**Turn a $5 ESP32-S3 board into a physical BLE Mouse + Keyboard controller for any real iPhone — powered by any Vision LLM.**

*No jailbreak. No companion app. No mobile hacking. Pure native iOS Bluetooth HID + natural curved motion + Set-of-Mark visual grounding.*

[中文完整指南 (README_CN.md)](./README_CN.md) · [**⚡ 10-Second Web Flasher**](https://wenhanting.github.io/iphone-ble-agent/) · [**🤖 AI Agent Auto-Setup (AGENTS.md)**](./AGENTS.md) · [**💡 Request a Feature**](https://github.com/wenhanting/iphone-ble-agent/issues/new/choose) · [**💬 Discussions**](https://github.com/wenhanting/iphone-ble-agent/discussions)

---

## Why This Exists

iOS intentionally locks down software-level touch injection for third-party automation tools. Instead of jailbreaking or using fragile workarounds, **iPhone-BLE-Agent** operates strictly through Apple's officially supported **Bluetooth Pointer (AssistiveTouch) + Bluetooth Hardware Keyboard** stack:

```text
+-----------------------+    JSON Action    +---------------------------+
|   Any Vision LLM      | ----------------> |  Python Host Agent        |
| (GPT/Qwen/DeepSeek..) |                   |  Set-of-Mark + Local OCR  |
+-----------------------+                   +-------------+-------------+
                                                          | USB Serial (115200)
                                                          | OTG or COM/TTL
+-----------------------+  USB / AirPlay    +-------------v-------------+
|   Real iPhone         | ----------------> |  ESP32-S3 (~$5)           |
|   (No Jailbreak)      | <================ |  v2.1 BLE Mouse + KB HID  |
+-----------------------+  Encrypted BLE    +---------------------------+
                           Minimum-Jerk Arc
```

### Core Features

- **Dual-Port Serial (`v2.1.0`)**: Works over **both** the native USB-JTAG (`OTG`) port and the UART bridge (`COM`/`TTL`) port — plug into either port and replies route back automatically.
- **BLE Composite HID (Mouse + Keyboard) + Multi-Phone Ready**: Combines a 3-button pointer (`Report ID 1`) and 6-key rollover keyboard (`Report ID 2`). Scan Response is enabled so custom Bluetooth names up to 24 characters (`NAME <label>`, persisted in NVS) never overflow the legacy 31-byte advertising packet.
- **Natural Curved Motion Engine (`motion.h`)**:
  - **Swipes (`NDRAG`)**: Asymmetric Minimum-Jerk velocity profile + quadratic Bézier thumb arc + micro timing jitter.
  - **Taps (`TAP` / `goto_logic`)**: Constant-velocity calibrated steps inside iOS's linear pointer regime, plus relative cursor tracking to cut down repetitive top-left `HOME` resets and optional pixel jitter (`jitter_px`).
- **Multi-Screen Calibration Presets (`agent/hw.py`)**: Ships presets for both modern full-screen iPhones (`modern`, e.g., `646x1400`) and 16:9 models (`classic16x9`, e.g., `788x1400`), plus JSON calibration-file overrides and `--slot` multi-phone guards.
- **1-Second Text Input**: Physical BLE keyboard typing (`TYPE`) plus safe macOS Universal Clipboard paste (`Cmd+V`) that backs up and restores your host clipboard.
- **Universal Cross-App Vision Agent**: Overlays numbered OCR bounding boxes (Set-of-Mark) + a 100px coordinate ruler grid onto every screenshot so any OpenAI-compatible VLM can operate arbitrary iOS apps.
- **Human-in-the-Loop Safety Gate**: Automatically halts before payments, password/OTP fields, account deletion, or public posting/messaging.
- **10-Second Browser Web Flasher**: Flash pre-compiled v2.1 firmware directly in Chrome/Edge via [Web Serial](https://wenhanting.github.io/iphone-ble-agent/) — zero Arduino/ESP-IDF setup required.

### What's New in v2.1.0
- Dual-port serial (`Serial` OTG + `Serial0` COM/TTL) — replies route to whichever port sent the command, boot events broadcast to both.
- Enabled BLE Scan Response (`adv->enableScanResponse(true)`) fixing silent advertising failures when using names >17 chars (e.g., `iPhone-BLE-Agent-2`).
- Added NVS-persisted `NAME [label]` command and `flash.py --ble-name <label>` for multi-phone fleets using one shared prebuilt binary.
- Added `slot` isolation, `expected_name` checking, `classic16x9` (`788x1400`) preset, and relative cursor tracking in `agent/hw.py`.
- Added `--slot` multi-window support in `agent/screen_window.py` (`-p 0` dynamic port for UxPlay).
- **Known iOS AirPlay Tip**: On some 16:9 iPhones, full-screen video feeds (e.g., Douyin Home tab) switch AirPlay mirroring into video-only pillarbox mode; switching to the Profile/Messages tab or using USB QuickTime restores full UI mirroring.
- **Upgrade Tip (`v2.0 → v2.1`)**: If an already-paired iPhone reconnects with `connected=1 encrypted=1 ready=0` after flashing, toggle disconnect/reconnect (or Forget & re-pair) once in iPhone Bluetooth settings to re-subscribe mouse & keyboard HID.

---

## Hardware BOM (~$5 / ¥30)

| Part | Recommended Spec | Notes |
|---|---|---|
| MCU Board | **ESP32-S3-N16R8** (16MB Flash + 8MB OPI PSRAM, dual USB-C) | Plug into either `COM`/`TTL` or `OTG` port (`v2.1` dual-port) |
| Cable | Data-capable USB-C cable | On Mac, if C-to-C isn't detected, use USB-A to USB-C via a hub |
| Phone | Any iPhone (iOS 15+) | Enable **Settings → Accessibility → Touch → AssistiveTouch** |

---

## Quick Start (3 Minutes)

> **Using Claude Code / Codex / Cursor / OpenClaw?**  
> Plug your ESP32-S3 board in and hand this repo link straight to your AI Agent:  
> *"Clone `https://github.com/wenhanting/iphone-ble-agent`, read `AGENTS.md`, flash my ESP32-S3 board, and walk me through pairing and screen setup."*

### 1. Flash Firmware (10 Seconds — Browser or CLI)
- **Option A — Browser One-Click**: Plug your ESP32-S3 `COM`/`TTL` or `OTG` port into your computer, open [**https://wenhanting.github.io/iphone-ble-agent/**](https://wenhanting.github.io/iphone-ble-agent/) in Chrome/Edge, and click **Connect & Flash v2.1 Firmware**.
- **Option B — CLI / AI Agent One-Command**:
  ```bash
  git clone https://github.com/wenhanting/iphone-ble-agent.git && cd iphone-ble-agent
  python3 -m venv .venv && source .venv/bin/activate
  pip install -r requirements.txt
  python agent/flash.py
  ```
- Wait for the onboard LED to blink blue slowly (`fw=2` verified automatically).

*(Prefer building from source? Open `firmware/iphone_ble_agent/` in Arduino IDE / `arduino-cli` with `esp32` core + `NimBLE-Arduino`.)*

### 2. Pair iPhone Bluetooth
1. On iPhone: **Settings → Accessibility → Touch → AssistiveTouch → ON** (ensure *Perform Touch Gestures* is ON, *Tracking Sensitivity* ~75%).
2. On iPhone: **Settings → Bluetooth → `iPhone-BLE-Agent` → Pair**.
3. Onboard LED turns solid green. Press the board's physical `BOOT` button to verify a swipe-up gesture immediately.

### 3. Open iPhone Screen Mirror Window & Run the Agent (macOS)
```bash
# 1) Verify hardware link (mouse + keyboard)
python agent/remote_cli.py status
python agent/remote_cli.py swipe up

# 2) Open a screen mirror window (pick one; SCREEN_SOURCE=window:auto detects all 3)
python agent/screen_window.py --mode quicktime               # USB, zero install (recommended)
# python agent/screen_window.py --mode airplay --build-uxplay # Wireless open-source AirPlay window (UxPlay)
# python agent/screen_window.py --mode mirroring              # Native macOS 15+ iPhone Mirroring
python agent/screen.py --check

# 3) Configure any OpenAI-compatible Vision LLM and run
cp .env.example .env
# Edit .env with your OPENAI_API_KEY, OPENAI_BASE_URL, VLM_MODEL
python agent/phone_agent.py "Go to Home screen, open Notes, and tell me the top 2 note titles."
```

### Platform Support Matrix

| Capability | macOS | Windows / Linux |
|---|---|---|
| Browser Web Flasher & CLI `agent/flash.py` | ✅ Full | ✅ Full |
| BLE Mouse + Keyboard Serial Control (`remote_cli.py` / `hw.py`) | ✅ Full | ✅ Full |
| Screen Window Capture (`screen_window.py` / `screen.py`) & Local Vision OCR (`ocr.py`) | ✅ Full | 🚧 macOS only for now (custom `--screen-sock` supported; Windows PRs welcome) |

---

## Serial Text Protocol (115200 baud)

You can drive the ESP32-S3 from any language (Python, Node.js, Go, Rust) via newline-terminated ASCII commands:

| Command | Description |
|---|---|
| `NAME [label]` | Read or set persistent BLE advertising name (3–24 chars `[A-Za-z0-9_-]`, reboot to apply) |
| `PING` / `STATUS` | Health check / full BLE mouse & keyboard telemetry (`fw=2`, `fw_ver=2.1.0`, `ready`, `kb_sub`) |
| `HOME` | Reset pointer to top-left origin `(0, 0)` |
| `GOTO <x> <y>` / `TAP <x> <y>` | Move or tap in calibrated logical space (`390x844`) |
| `MOVE <dx> <dy>` | Relative HID move |
| `NDRAG <dx> <dy> <ms> <curve> <epoch> <actions>` | Anchored curved Minimum-Jerk drag |
| `SWIPE_UP` / `SWIPE_DOWN` / `SWIPE_LEFT` / `SWIPE_RIGHT` | Built-in natural curved swipe gestures |
| `KEY <mod> <keycode>` | Send USB HID key combo (e.g., `KEY 8 25` = `Cmd+V`, `KEY 0 40` = `Enter`) |
| `TYPE <ascii>` | Type ASCII characters with natural inter-key timing |

---

## Responsible Use & Disclaimer

This repository is released under the **MIT License** strictly for **personal accessibility assistance, UI/QA testing, content research, and embedded AI research**.  
Do **not** use this project for spam, fake engagement, automated scraping/botting that violates platform Terms of Service, or bypassing access controls. You are solely responsible for complying with applicable laws and platform rules.

---

## Feedback, Feature Requests & Community

Building something with **iPhone-BLE-Agent** or need support for another ESP32 board, iPhone calibration preset, Windows/Linux capture backend, new gestures, or VLM provider? We actively welcome requests (English & Chinese both welcome):

- **💡 Request a Feature**: [Open a Feature Request](https://github.com/wenhanting/iphone-ble-agent/issues/new?template=feature_request.yml)
- **🔧 New Board / iPhone Calibration**: [Request Hardware Support](https://github.com/wenhanting/iphone-ble-agent/issues/new?template=hardware_support.yml)
- **🐛 Report a Bug**: [Open a Bug Report](https://github.com/wenhanting/iphone-ble-agent/issues/new?template=bug_report.yml)
- **💬 Q&A & Ideas**: [Join GitHub Discussions](https://github.com/wenhanting/iphone-ble-agent/discussions)

---

## Author & Contact

Built by **Hanting Wen (文瀚霆)** — Founder of **CS Fusion (炭圭合体)**.  
*I distill what I've actually done.*

- GitHub: [@wenhanting](https://github.com/wenhanting)
- X: [@HantingWen](https://x.com/HantingWen)
- WeChat Channels (视频号): `非技术老板的AI翻身路`
- Email: [whanting06@gmail.com](mailto:whanting06@gmail.com)
