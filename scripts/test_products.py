import unittest
from unittest.mock import patch

from products import allocations, products, receiver_role, registry, snapshot


class ProductTest(unittest.TestCase):
    def setUp(self):
        rows = products()["hardware"]
        self.hardware = {(row["productId"], row["hardwareRevision"]): row for row in rows}
        self.assertEqual(len(self.hardware), len(rows))
        self.evo = self.hardware["elisionio.evo", 1]
        self.receiver = self.hardware["elisionio.receiver", 1]

    @patch("products.source", return_value={"baseCommit": "ab" * 20, "inputsSha256": "cd" * 32})
    @patch("products.check_build")
    def test_one_build_per_registration_and_deterministic_digest(self, check, _source):
        for rows in (list(self.hardware.values()), [self.receiver, dict(self.evo, hardwareRevision=2), self.evo]):
            with self.subTest(rows=rows), patch("products.products", return_value=registry(rows)):
                records = {i: (row, {"keys": [1]} if row["role"] == "keyboard" else None)
                           for i, row in enumerate(rows)}
                check.side_effect = lambda i, _zephyr: records[i]
                ids = list(records)
                first = snapshot(ids, None)
                self.assertEqual(first, snapshot(ids[::-1], None))
                self.assertEqual(set(first["layouts"]), {
                    f"{row['productId']}@{row['hardwareRevision']}" for row in rows if row["role"] == "keyboard"})
                for i in ids:
                    for invalid in (ids[:i] + ids[i+1:], ids + [i]):
                        with self.assertRaises(ValueError):
                            snapshot(invalid, None)
                records[rows.index(self.evo)] = (self.evo, {"keys": [2]})
                self.assertNotEqual(first["layouts"]["elisionio.evo@1"]["sha256"],
                                    snapshot(ids, None)["layouts"]["elisionio.evo@1"]["sha256"])

    def test_registered_hardware(self):
        self.assertNotIn(("lab.promicro", 1), self.hardware)
        self.assertEqual(self.evo, {
            "productId": "elisionio.evo", "role": "keyboard", "hardwareRevision": 1,
            "board": "eio_core_v1/nrf52840", "label": "PH60 SC2 EVO",
            "vendorId": 0x5048, "usbProductId": 0xf001,
        })
        self.assertEqual(self.receiver, {
            "productId": "elisionio.receiver", "role": "receiver", "hardwareRevision": 1,
            "board": "elide_receiver/nrf52840", "label": "Elide Receiver",
            "vendorId": 0x5048, "usbProductId": 0xff11,
        })

    def test_receiver_role_is_independent_of_transport(self):
        keyboard = dict(CONFIG_ELIDE_KEYBOARD="y", CONFIG_ELIDE_RADIO="y", CONFIG_ELIDE_SCI="y")
        self.assertFalse(receiver_role(keyboard))
        for esb, slot in [("y", "n"), ("n", "y"), ("y", "y")]:
            self.assertTrue(receiver_role(dict(CONFIG_ELIDE_RADIO_DONGLE=esb, CONFIG_ELIDE_SLOT_RX=slot)))

    def test_permanent_ids(self):
        initial = [{"productId": "vendor.one", "role": "keyboard"}]
        retired = [dict(initial[0], role="reserved")]
        self.assertEqual(allocations(retired, initial), {"vendor.one": "reserved"})
        for rows, prior in [([], initial), (initial, retired), (initial * 2, initial),
                            ([dict(initial[0], role="receiver")], initial), ([], retired)]:
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                allocations(rows, prior)

    def test_revisions_and_conflicts(self):
        later = dict(self.evo, hardwareRevision=2)
        self.assertEqual(len(registry([self.evo, later])["hardware"]), 2)
        for item in [self.evo, dict(later, role="receiver"), dict(later, hardwareRevision=0),
                     dict(later, hardwareRevision=65536)]:
            with self.subTest(item=item), self.assertRaises(ValueError):
                registry([self.evo, item])

    def test_wire_id(self):
        registry([dict(self.evo, productId="a." + "b" * 29)])
        for product in ["EVO", "a.b.c", "a.", "a." + "b" * 30, "a.键盘"]:
            with self.subTest(product=product), self.assertRaises(ValueError):
                registry([dict(self.evo, productId=product)])


if __name__ == "__main__":
    unittest.main()
