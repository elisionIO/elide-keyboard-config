"""Public projection of a built keyboard. Never serialize DTS nodes or Kconfig."""
import hashlib
import json
import struct


def require(condition, message):
    if not condition:
        raise ValueError(message)


def cells(node, prop):
    return [v for v, in struct.iter_unpack(">I", node.props[prop].value)]


def digest(value):
    body = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(body.encode()).hexdigest()


def public_layout(nodes):
    layout = nodes["elide_layout"]
    rows, columns = cells(layout, "matrix")
    unit = layout.props["unit"].to_num()
    require(0 < rows <= 32 and 0 < columns <= 32 and unit == 100, "Unsupported geometry")
    # This static profile supports simple strips or unlit keys. Never flatten
    # conditional keys, controls or many-to-many LED links into a fallback.
    leds = layout.nodes.get("leds")
    require(not {"keys", "options", "controls"}.intersection(layout.nodes)
            and (leds is None or not leds.nodes), "Dynamic layout requires separate review")
    mask = cells(nodes["elide_matrix"], "actual-key-mask")
    require(len(mask) == columns and all(bits < 1 << rows for bits in mask), "Invalid key mask")
    active = {(r, c) for c, bits in enumerate(mask) for r in range(rows) if bits & (1 << r)}
    require(active, "Empty matrix")
    links = cells(leds, "keys") if leds and "keys" in leds.props else []
    count = nodes["led_strip"].props["chain-length"].to_num() if "led_strip" in nodes else 0
    pixels = {pair: i for i, pair in enumerate(zip(links[::2], links[1::2]))}
    require(len(links) == 2 * count and len(pixels) == count and pixels.keys() <= active,
            "Invalid LED links or strip length")

    keys = []
    for row in layout.nodes["rows"].nodes.values():
        r = row.props["row"].to_num()
        require(("widths" in row.props) != ("keys" in row.props), "Expected a single geometry")
        geometry = []
        if "widths" in row.props:
            x = row.props["x"].to_num(signed=True) if "x" in row.props else 0
            y = row.props["y"].to_num(signed=True) if "y" in row.props else 0
            for width in cells(row, "widths"):
                geometry.append((width, unit, x, y, 0, 0, 0))
                x += width
        else:
            geometry = list(struct.iter_unpack(">IIiiiii", row.props["keys"].value))
        cols = cells(row, "columns") if "columns" in row.props else range(len(geometry))
        require(len(cols) == len(geometry), "Column count mismatch")
        for c, (width, height, x, y, angle, rx, ry) in zip(cols, geometry):
            require((r, c) in active and 0 < width <= 65535 and 0 < height <= 65535
                    and all(-32768 <= v <= 32767 for v in (x, y, angle, rx, ry)), "Invalid geometry")
            if not angle:
                require(not any(not k["r"] and x < k["x"] + k["width"] and k["x"] < x + width
                                and y < k["y"] + k["height"] and k["y"] < y + height for k in keys),
                        "Overlapping unrotated keys")
            keys.append(dict(id=len(keys), row=r, column=c, x=x, y=y, width=width,
                             height=height, r=angle, rx=rx, ry=ry, led=pixels.get((r, c), -1)))
    positions = [(key["row"], key["column"]) for key in keys]
    require(len(keys) == len(active) and set(positions) == active, "Geometry differs from mask")
    caps = cells(layout, "caps-lock-keys") if "caps-lock-keys" in layout.props else []
    require(not caps or tuple(caps) in active, "Invalid Caps Lock position")
    layers = []
    for name, layer in nodes["elide_keymap"].nodes.items():
        values = cells(layer, "bindings")
        require(len(values) == rows * columns and all(not v or divmod(i, columns) in active
                for i, v in enumerate(values)), "Binding outside matrix")
        if not layers:
            require(name == "base" and sum(bool(v) for v in values) == len(keys), "Base differs from mask")
        layers.append([values[r * columns + c] for r, c in positions])
    require(layers, "Missing keymap")
    return dict(name=layout.props["name"].to_string(), matrix=dict(rows=rows, columns=columns),
                units_per_key=unit, caps_lock_key=positions.index(tuple(caps)) if caps else -1,
                ledCount=count, keys=keys, defaults=layers)
