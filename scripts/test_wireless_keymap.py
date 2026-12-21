# SPDX-License-Identifier: MIT
"""Check the physical EVO shortcuts independently of protocol/catalog exports."""
import re
import unittest
from pathlib import Path


KEYMAP = (Path(__file__).resolve().parents[1] / "boards/shields/ph60_sc2_evo"
          / "ph60_sc2_evo.keymap")


class WirelessKeymapTest(unittest.TestCase):
    def layer(self, name):
        source = re.sub(r"/\*.*?\*/|//[^\n]*", "", KEYMAP.read_text(encoding="utf-8"), flags=re.S)
        match = re.search(r"\b" + name + r"\s*\{\s*bindings\s*=\s*<([^>]+)>", source)
        self.assertIsNotNone(match, name)
        cells = match.group(1).split()
        self.assertEqual(len(cells), 5 * 14, name)
        return cells

    def test_evo_number_row_and_maintenance_controls(self):
        base, fn, wireless = [self.layer(layer) for layer in ("base", "function", "wireless")]
        self.assertEqual(base[:15], "K_ESC K_1 K_2 K_3 K_4 K_5 K_6 K_7 K_8 K_9 K_0 K_MINUS K_EQUAL K_BACKSPACE K_TAB".split())
        self.assertEqual(base[40], "K_ENTER")
        self.assertEqual(base[48], "K_B")
        self.assertEqual(fn[48], "ELIDE_KEY_WIRELESS_LAYER")
        self.assertEqual(fn[6], "K_F6")
        self.assertEqual(wireless[1:7], [f"ELIDE_KEY_WIRELESS_{n}" for n in range(1, 7)])
        self.assertEqual(wireless[13], "ELIDE_KEY_BLE_CLEAR")
        self.assertEqual(wireless[14], "ELIDE_KEY_OUTPUT_TOGGLE")
        self.assertEqual(base[15:18], ["K_Q", "K_W", "K_E"])
        self.assertEqual(wireless[15:18], ["ELIDE_KEY_BLOCKED"] * 3)
        self.assertEqual(wireless[18], "ELIDE_KEY_BOOTLOADER")
        self.assertEqual(wireless[40], "ELIDE_KEY_SYSTEM_OFF")
        self.assertEqual(wireless.count("ELIDE_KEY_OUTPUT_TOGGLE"), 1)


if __name__ == "__main__":
    unittest.main()
