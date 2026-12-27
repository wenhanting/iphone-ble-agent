# AGENTS.md — Automated Setup & Operation Guide for AI Coding Agents

This file tells any AI Agent (Claude Code, Codex, OpenClaw, Cursor, Antigravity, etc.) how to take a user who has an **ESP32-S3-N16R8** board and an **iPhone** from zero to a working physical AI phone controller.

## Platform Support Boundaries (Be Honest With the User Up Front)

- **macOS (Apple Silicon & Intel)**: **Full end-to-end support** — one-command CLI flashing, BLE Mouse + Keyboard control, screen mirror capture (QuickTime USB / iPhone Mirroring / open-source UxPlay wireless AirPlay window), macOS Vision local OCR, Universal Clipboard Chinese text paste, and universal Vision LLM agent (`agent/phone_agent.py`).
- **Windows / Linux**: **Flashing + BLE serial HID control only** (`agent/flash.py`, `agent/remote_cli.py`, `agent/hw.py`). Screen window capture (`agent/screen.py`) and Apple Vision OCR (`agent/ocr.py`) currently target macOS; tell Windows/Linux users this honestly before starting.

## What You Cannot Do for the User (Ask Them Briefly When Needed)

1. Plugging the USB-C data cable into either the board's **`COM` / `TTL`** or **`OTG`** port (v2.1 supports both).
2. Enabling iPhone **AssistiveTouch** and tapping **Pair** for `iPhone-BLE-Agent` in iPhone Bluetooth settings.
3. Supplying their own OpenAI-compatible Vision LLM API key in `.env`.

---

## Step-by-Step Automated Setup Procedure

### Step 1: Create Virtual Environment & Install Dependencies
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```
This installs `pyserial`, `opencv-python-headless`, `numpy`, and `esptool`.

### Step 2: Detect Board & Flash Prebuilt v2.1 Firmware (10 Seconds)
First check connected serial ports:
```bash
python agent/flash.py --list-ports
```
- If no likely ESP32-S3 port appears, ask the user to plug a **data-capable** USB-C cable into either the **`COM` / `TTL`** or **`OTG`** port. (macOS tip: if a C-to-C cable does not enumerate, use a USB-A to USB-C cable through a hub/adapter.)
- Once a port is visible, flash the precompiled v2.1 firmware directly from `docs/manifest.json` and run automatic post-flash verification:
```bash
python agent/flash.py
# For a second board in a multi-phone setup:
python agent/flash.py --port <PORT_2> --ble-name iPhone-BLE-Agent-2
```
- Confirm output reports `OK: 固件已成功烧录并握手通过` with `fw=2` and `fw_ver=2.1.0`. (Users who prefer a browser UI can also use https://wenhanting.github.io/iphone-ble-agent/ in Chrome/Edge.)
- If upgrading a previously paired board and `connected=1 encrypted=1` stays `ready=0`, instruct the user to disconnect/reconnect (or Forget & re-pair) once in iPhone Bluetooth settings.

### Step 3: Guide User Through One-Time iPhone Pairing & Verify Both HID Channels
Ask the user to do two quick actions on their iPhone:
1. **Settings -> Accessibility -> Touch -> AssistiveTouch -> ON** (confirm **Perform Touch Gestures** is ON; set **Tracking Sensitivity** near ~75%).
2. **Settings -> Bluetooth -> tap `iPhone-BLE-Agent` -> Pair** (board LED turns from slow blue blink to solid green).

Then verify both mouse (`ready=1`) and keyboard (`kb_sub=1`) channels over serial:
```bash
python agent/remote_cli.py status
python agent/remote_cli.py swipe up
```
Do not proceed until `ready=1` is confirmed and the user sees the phone scroll naturally.

### Step 4: Start the iPhone Screen Mirror Window (macOS)
Check whether a mirror window is already visible:
```bash
python agent/screen_window.py --check
```
If none is running, offer/launch one of the three built-in modes:
- **Zero-install USB mirror (recommended, fastest, also charges the iPhone)**:
  ```bash
  python agent/screen_window.py --mode quicktime
  ```
  Ask the user to click the small dropdown arrow next to the red record button and select their iPhone (no need to press record).
- **Standalone wireless AirPlay window (open-source UxPlay, works with any iPhone on the same Wi-Fi)**:
  ```bash
  python agent/screen_window.py --mode airplay --build-uxplay
  ```
  Then ask the user to open iPhone Control Center -> Screen Mirroring -> `iPhone-BLE-Screen`.
- **Native macOS 15+ iPhone Mirroring**:
  ```bash
  python agent/screen_window.py --mode mirroring
  ```

Verify screen capture works cleanly (`SCREEN_SOURCE=window:auto` detects UxPlay, iPhone Mirroring, or QuickTime automatically):
```bash
python agent/screen.py --check
```
Confirm JSON returns `"ok": true` with realistic portrait dimensions.

### Step 5: Configure Vision LLM & Run First End-to-End Task
1. Copy `.env.example` to `.env` if missing, and have the user fill `OPENAI_API_KEY`, `OPENAI_BASE_URL`, and `VLM_MODEL` (any OpenAI-compatible Vision model works).
2. Run a harmless read-only smoke test:
```bash
python agent/phone_agent.py "Go to the Home screen, open Notes, and read the top 2 note titles."
```

---

## Hard Safety Rules for Agents Operating a Real Phone

- **NEVER** complete payments, enter passwords/OTPs, approve logins/2FA prompts, delete accounts/data, or post public comments/messages without pausing and getting explicit per-action confirmation from the user.
- **NEVER** use this project for spam, fake engagement, automated scraping/botting, or violating platform Terms of Service.
- **NEVER** modify or commit `.env` or leak user credentials/screenshots.
