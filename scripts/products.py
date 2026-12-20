"""Check registered targets and export a public snapshot from their Zephyr builds."""
import argparse
import json
import re
import hashlib
import subprocess
import sys
from pathlib import Path

if __package__:
    from .hardware import digest, public_layout, require
else:
    from hardware import digest, public_layout, require

ROOT = Path(__file__).resolve().parents[1]
# Registration is explicit. Never infer approval from a new board or build target.
TARGETS = (
    ("keyboard", "eio_core_v1/nrf52840", "ph60_sc2_evo"),
    ("receiver", "elide_receiver/nrf52840", None),
)


def field(source, pattern):
    matches = re.findall(pattern, source, re.MULTILINE)
    if len(matches) != 1:
        raise ValueError(f"Expected one {pattern}, got {len(matches)}")
    return matches[0]


def read_target(role, target, shield):
    board, soc = target.split("/")
    root = ROOT / "boards" / "elisionio" / board
    spec = (root / "board.yml").read_text(encoding="utf-8")
    if not re.search(rf"^  name: {board}$", spec, re.M) or not re.search(rf"^    - name: {soc}$", spec, re.M):
        raise ValueError(f"Unknown board target {target}")
    config = (root / f"{board}_defconfig").read_text(encoding="utf-8")
    if shield:
        root = ROOT / "boards" / "shields" / shield
        config += "\n" + (root / f"{shield}.conf").read_text(encoding="utf-8")
        hardware = (root / f"{shield}.overlay").read_text(encoding="utf-8")
        boot = (root / "bootloader.dtsi").read_text(encoding="utf-8")
        rev = field(boot, r"^\s*hw-rev\s*=\s*<(\w+)>;")
    else:
        hardware = (root / f"{board}.dts").read_text(encoding="utf-8")
        rev = field(hardware, r"^\s*elide-hw-rev\s*=\s*<(\w+)>;")
    return {
        "productId": field(hardware, r'^\s*elide-product-id\s*=\s*"([^"]+)";'),
        "hardwareRevision": int(rev, 0),
        "board": target,
        "role": role,
        "label": field(config, r'^CONFIG_ELIDE_PRODUCT_NAME="([^"]+)"$'),
        "vendorId": int(field(config, r"^CONFIG_ELIDE_USB_VID=(\w+)$"), 0),
        "usbProductId": int(field(config, r"^CONFIG_ELIDE_USB_PID=(\w+)$"), 0),
    }


def registry(entries):
    seen = set()
    roles = {}
    for entry in entries:
        product = entry["productId"]
        rev = entry["hardwareRevision"]
        if len(product) > 31 or not re.fullmatch(r"[a-z][a-z0-9-]*\.[a-z][a-z0-9-]*", product):
            raise ValueError(f"Invalid product ID {product}")
        if not 1 <= rev <= 65535 or (product, rev) in seen:
            raise ValueError(f"Duplicate or invalid revision for {product}")
        if roles.setdefault(product, entry["role"]) != entry["role"]:
            raise ValueError(f"Conflicting roles for {product}")
        seen.add((product, rev))
    return {"schema": 2, "hardware": entries}


def allocations(rows, previous=()):
    """Products can retire. Their IDs can never be reused or change roles."""
    roles = {}
    for row in rows:
        require(set(row) == {"productId", "role"}, "Invalid allocation")
        product, role = row["productId"], row["role"]
        require(isinstance(product, str) and len(product) <= 31 and not product.startswith("test.") and
                re.fullmatch(r"[a-z][a-z0-9-]*\.[a-z][a-z0-9-]*", product), "Invalid permanent ID")
        require(product not in roles and role in ("receiver", "keyboard", "reserved"),
                "Duplicate allocation or invalid role")
        roles[product] = role
    if previous:
        for product, role in allocations(previous).items():
            require(roles.get(product) in (role, "reserved"), f"Removed or reassigned ID {product}")
    return roles


def products():
    result = registry([read_target(*target) for target in TARGETS])
    ledger = allocations(json.loads((ROOT / "product-ids.json").read_text(encoding="utf8")))
    active = {k: v for k, v in ledger.items() if v != "reserved"}
    require(active == {row["productId"]: row["role"] for row in result["hardware"]},
            "Hardware differs from permanent ID ledger")
    return dict(result, reserved=sorted(ledger.keys() - active.keys()))


def receiver_role(cfg):
    # A receiver can support both ESB and BLE/SCI. A keyboard can also have a radio.
    return any(cfg.get(flag) == "y" for flag in ("CONFIG_ELIDE_RADIO_DONGLE", "CONFIG_ELIDE_SLOT_RX"))


def check_build(build, zephyr):
    """Check effective DTS and Kconfig, including build-time overrides."""
    sys.path.insert(0, str(zephyr / "scripts/dts/python-devicetree/src"))
    from devicetree.dtlib import DT

    output = build / "zephyr"
    tree = DT(str(output / "zephyr.dts"))
    user = tree.get_node("/zephyr,user")
    cfg = dict(line.split("=", 1) for line in (output / ".config").read_text(encoding="utf-8").splitlines()
               if line.startswith("CONFIG_"))
    receiver = receiver_role(cfg)
    revision = (user.props["elide-hw-rev"] if receiver else
                tree.label2node["elide_bootloader"].props["hw-rev"])
    actual = {
        "productId": user.props["elide-product-id"].to_string(),
        "hardwareRevision": revision.to_num(),
        "board": json.loads(cfg["CONFIG_BOARD_TARGET"]),
        "role": "receiver" if receiver else "keyboard",
        "label": json.loads(cfg["CONFIG_ELIDE_PRODUCT_NAME"]),
        "vendorId": int(cfg["CONFIG_ELIDE_USB_VID"], 0),
        "usbProductId": int(cfg["CONFIG_ELIDE_USB_PID"], 0),
    }
    if actual not in products()["hardware"]:
        raise ValueError(f"Build differs from product registration: {actual}")
    keyboard = cfg.get("CONFIG_ELIDE_KEYBOARD") == "y"
    require(keyboard != receiver, "Build role disagrees with keyboard support")
    layout = public_layout(tree.label2node) if keyboard else None
    if keyboard:
        require(cfg.get("CONFIG_ELIDE_LAYOUT") == "y", "Keyboard layout service missing")
        require(bool(layout["ledCount"]) == (cfg.get("CONFIG_ELIDE_LIGHTING") == "y"),
                "Lighting disagrees with board")
    else:
        require(not {"elide_matrix", "elide_layout", "elide_keymap"}.intersection(tree.label2node),
                "Receiver has keyboard dependencies")
    print(f"{build}: {actual['productId']} rev {actual['hardwareRevision']} verified")
    return actual, layout


def source(commit):
    if (ROOT / ".git").exists():
        require(not commit, "Use Git HEAD inside a checkout")
        commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    require(commit and re.fullmatch("[0-9a-f]{40}", commit), "Expected full source commit")
    # Include working-tree inputs even when validating a proposed snapshot before commit.
    files = [ROOT / "build.yaml", ROOT / "product-ids.json", Path(__file__), ROOT / "scripts/hardware.py"]
    files.extend(path for path in (ROOT / "boards").rglob("*") if path.is_file())
    return {"baseCommit": commit, "inputsSha256": digest({
        path.relative_to(ROOT).as_posix(): hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        for path in files
    })}


def snapshot(builds, zephyr, commit=None):
    result = products()
    verified = [check_build(path, zephyr) for path in builds]
    layouts = {}
    for target in result["hardware"]:
        matches = [layout for info, layout in verified if info == target]
        require(len(matches) == 1, f"Expected one build for {target['productId']}")
        if matches[0]:
            key = f"{target['productId']}@{target['hardwareRevision']}"
            layouts[key] = {"sha256": digest(matches[0]), "layout": matches[0]}
    return dict(result, source=source(commit), layouts=layouts)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--check", type=Path)
    action.add_argument("--output", type=Path)
    parser.add_argument("--build", type=Path, action="append", required=True)
    parser.add_argument("--zephyr", type=Path, default=Path("zephyr"))
    parser.add_argument("--base-commit", help="Full source revision for an exported working tree")
    args = parser.parse_args()
    if args.check or args.output:
        data = snapshot(args.build, args.zephyr, args.base_commit)
        if args.check:
            if json.loads(args.check.read_text(encoding="utf-8")) != data:
                parser.error("Hardware snapshot differs from registered builds")
        else:
            args.output.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n",
                                   encoding="utf-8", newline="\n")
    else:
        for build in args.build:
            check_build(build, args.zephyr)
