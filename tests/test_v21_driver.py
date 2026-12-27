"""Offline unit tests for iPhone-BLE-Agent v2.1 host driver & manifest (no hardware touched)."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import unittest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "agent"))

import flash  # noqa: E402
import hw  # noqa: E402


class FakeSerial:
    def __init__(self, *replies: bytes):
        self.replies = list(replies)
        self.writes: list[str] = []

    def write(self, data: bytes) -> int:
        self.writes.append(data.decode("ascii"))
        return len(data)

    def readline(self) -> bytes:
        return self.replies.pop(0) if self.replies else b""

    def close(self) -> None:
        pass


class TestReleaseV21(unittest.TestCase):
    def test_manifest_and_binaries_exist(self):
        version, parts = flash.load_manifest_parts()
        self.assertEqual(version, "2.1.0")
        self.assertEqual([off for off, _ in parts], [0x0, 0x8000, 0x10000])
        fw = (REPO / "docs" / "firmware" / "firmware.bin").read_bytes()
        self.assertIn(b"iPhone-BLE-Agent", fw)
        self.assertIn(b"fw_ver=2.1.0", fw)
        self.assertIn(b"REBOOT_TO_APPLY", fw)

    def test_slot2_requires_explicit_port(self):
        with self.assertRaises(hw.HardwareError):
            hw.BLEPhoneBoard(slot=2)

    def test_screen_presets_mapping(self):
        b_modern = hw.BLEPhoneBoard(port_path="/dev/cu.dummy1", slot=1, preset="modern")
        b_classic = hw.BLEPhoneBoard(port_path="/dev/cu.dummy2", slot=2, preset="classic16x9")
        self.assertEqual(b_modern.ref_w, 646.0)
        self.assertEqual(b_classic.ref_w, 788.0)
        lx1, ly1 = b_classic.px_to_logic(200, 900, 788, 1400)
        self.assertTrue(95 <= lx1 <= 115 and 435 <= ly1 <= 460, (lx1, ly1))

    def test_relative_cursor_tracking_reduces_home_calls(self):
        b = hw.BLEPhoneBoard(port_path="/dev/cu.dummy1", slot=1, preset="classic16x9")
        b._port = FakeSerial(
            b"OK GOTO\n",
            b"OK MOVE\n",
            b"OK MOVE\n",
            b"OK MOVE\n",
            b"OK GOTO\n",
        )
        b.goto_logic(100, 200)
        b.goto_logic(150, 250)
        b.goto_logic(200, 300)
        b.goto_logic(220, 320)
        b.goto_logic(100, 200)
        # Only hops 1 and 5 use GOTO (HOME); hops 2-4 use relative MOVE
        cmds = [w.split()[0] for w in b._port.writes]
        self.assertEqual(cmds, ["GOTO", "MOVE", "MOVE", "MOVE", "GOTO"])

    def test_set_ble_name_command(self):
        b = hw.BLEPhoneBoard(port_path="/dev/cu.dummy2", slot=2, expected_name="iPhone-BLE-Agent-2")
        b._port = FakeSerial(b"OK NAME iPhone-BLE-Agent-2 REBOOT_TO_APPLY\n")
        reply = b.set_ble_name("iPhone-BLE-Agent-2")
        self.assertIn("REBOOT_TO_APPLY", reply)
        self.assertEqual(b._port.writes, ["NAME iPhone-BLE-Agent-2\n"])


if __name__ == "__main__":
    unittest.main()
