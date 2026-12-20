import struct
import unittest
from types import SimpleNamespace

from hardware import public_layout


def prop(*values):
    return SimpleNamespace(value=struct.pack(">" + "I" * len(values), *values),
                           to_num=lambda: values[0])


def node(**props):
    return SimpleNamespace(props=props, nodes={})


def fixture():
    layout = node(matrix=prop(1, 3), unit=prop(100), name=SimpleNamespace(to_string=lambda: "Sparse"))
    row = node(row=prop(0), widths=prop(125, 175), columns=prop(0, 2))
    layout.nodes["rows"] = node()
    layout.nodes["rows"].nodes["row"] = row
    keymap = node()
    keymap.nodes["base"] = node(bindings=prop(4, 0, 5))
    matrix = node(**{"actual-key-mask": prop(1, 0, 1), "row-gpios": prop(1234)})
    return {"elide_matrix": matrix, "elide_layout": layout, "elide_keymap": keymap}


class PublicLayoutTest(unittest.TestCase):
    def test_projection_ignores_private_hardware_and_supports_unlit_keys(self):
        nodes = fixture()
        view = public_layout(nodes)
        self.assertEqual(set(view), {"name", "matrix", "units_per_key", "caps_lock_key",
                                     "ledCount", "keys", "defaults"})
        self.assertEqual(view["defaults"], [[4, 5]])
        self.assertEqual(view["ledCount"], 0)
        self.assertEqual([(k["column"], k["x"], k["led"]) for k in view["keys"]],
                         [(0, 0, -1), (2, 125, -1)])
        del nodes["elide_matrix"].props["row-gpios"]
        self.assertEqual(view, public_layout(nodes))

    def test_unrotated_keys_cannot_overlap(self):
        for x, rotation, ok in [(125, 0, True), (124, 0, False), (0, 0, False), (0, 10, True)]:
            nodes = fixture()
            nodes["elide_layout"].nodes["rows"].nodes["row"] = node(
                row=prop(0), columns=prop(0, 2), keys=prop(125, 100, 0, 0, 0, 0, 0, 125, 100, x, 0, rotation, 0, 0))
            with self.subTest(x=x, rotation=rotation):
                if ok:
                    self.assertEqual(len(public_layout(nodes)["keys"]), 2)
                else:
                    with self.assertRaisesRegex(ValueError, "Overlapping"):
                        public_layout(nodes)

    def test_wire_geometry_bounds(self):
        for width, x, ok in [(65535, 32767, True), (65536, 0, False), (100, 32768, False), (100, -32769, False)]:
            nodes = fixture()
            nodes["elide_layout"].nodes["rows"].nodes["row"] = node(
                row=prop(0), columns=prop(0, 2),
                keys=prop(125, 100, 0, 0, 0, 0, 0, width, 100, x & 0xffffffff, 0, 1, 0, 0))
            with self.subTest(width=width, x=x):
                if ok:
                    self.assertEqual(public_layout(nodes)["keys"][1]["width"], width)
                else:
                    with self.assertRaisesRegex(ValueError, "geometry"):
                        public_layout(nodes)

    def test_strip_order_is_independent_of_matrix_order(self):
        nodes = fixture()
        nodes["led_strip"] = node(**{"chain-length": prop(2)})
        leds = nodes["elide_layout"].nodes["leds"] = node(keys=prop(0, 2, 0, 0))
        self.assertEqual([k["led"] for k in public_layout(nodes)["keys"]], [1, 0])
        for invalid in [(0, 2), (0, 0, 0, 0), (0, 1, 0, 2)]:
            leds.props["keys"] = prop(*invalid)
            with self.subTest(links=invalid), self.assertRaises(ValueError):
                public_layout(nodes)

    def test_never_flatten_a_variant_or_map_an_empty_cell(self):
        for fault in ["dynamic", "mask", "column", "base", "layer"]:
            nodes = fixture()
            layout = nodes["elide_layout"]
            layers = nodes["elide_keymap"].nodes
            if fault == "dynamic":
                layout.nodes["options"] = node()
            elif fault == "mask":
                nodes["elide_matrix"].props["actual-key-mask"] = prop(1, 1, 1)
            elif fault == "column":
                layout.nodes["rows"].nodes["row"].props["columns"] = prop(0, 0)
            elif fault == "base":
                layers["base"] = node(bindings=prop(4, 0, 0))
            else:
                layers["fn"] = node(bindings=prop(0, 6, 0))
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                public_layout(nodes)


if __name__ == "__main__":
    unittest.main()
