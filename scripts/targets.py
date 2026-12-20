"""Reviewed release scope and validation for the two independent UF2 formats."""
import argparse
import hashlib
import json
import struct
from pathlib import Path

if __package__:
    from .products import ROOT, TARGETS, field, read_target, require
else:
    from products import ROOT, TARGETS, field, read_target, require

# Product registration alone does not authorize distribution.
APPROVED = {
    ("elisionio.evo", 1): ("Elide-PH60-SC2-EVO", "init-0.5"),
    ("elisionio.receiver", 1): ("Elide-Receiver", "uf2-s140"),
}
RECORD = struct.Struct("<16s32s64s8s16sII")
MARKER = b"ELIDE_PRODUCT_1\0"


def targets():
    result = []
    for role, full, shield in TARGETS:
        registered = read_target(role, full, shield)
        product, rev = registered["productId"], registered["hardwareRevision"]
        if (product, rev) not in APPROVED:
            continue
        name, boot = APPROVED[product, rev]
        board, chip = full.split("/")
        require(chip == "nrf52840" and not product.startswith(("test.", "fixture.")), "Unsupported target")
        entry = dict(productId=product, hardwareRevision=rev, board=board, chip=chip, role=role,
                     bootloader=boot, family=0xada52840, asset=name + ".uf2", profile="release")
        folder = ROOT / "boards/elisionio" / board
        if boot == "init-0.5":
            require(role == "keyboard" and shield, "Expected an Init keyboard")
            text = (folder / f"{board}_bootloader.dtsi").read_text(encoding="utf8")
            keyboard = (ROOT / "boards/shields" / shield / "bootloader.dtsi").read_text(encoding="utf8")

            def cell(key):
                return int(field(text + "\n" + keyboard, rf"^\s*{key}\s*=\s*<(\w+)>;"), 0)

            require(cell("uf2-family") == entry["family"] and "signed-only;" not in text + keyboard,
                    "Unsupported family or policy")
            entry.update(shield=shield, format="elim-v1", policy="open", hwRev=rev,
                         boardId=cell("controller-id") << 16 | cell("keyboard-id"), layoutId=cell("layout-id"),
                         recVendorId=cell("usb-vid"), recProductId=cell("usb-pid"),
                         vendorId=registered["vendorId"], usbProductId=registered["usbProductId"])
            partition = "app_partition"
        else:
            require(role == "receiver" and boot == "uf2-s140" and not shield, "Unsupported receiver")
            text = (folder / f"{board}.dts").read_text(encoding="utf8")
            partition = "code_partition"
            entry.update(format="uf2")
        base, size = field(text, rf"{partition}:\s*partition@\w+\s*\{{[^}}]*reg\s*=\s*<(\w+)\s+(\w+)>;")
        entry.update(appBase=int(base, 0), end=int(base, 0) + int(size, 0))
        result.append(entry)
    require(len(result) == len(APPROVED) == len({t["asset"] for t in result}) ==
            len({(t["productId"], t["hardwareRevision"]) for t in result}), "Missing or ambiguous approval")
    return result


def matrix(profile):
    require(profile in ("dev", "release"), "Invalid profile")
    rows = []
    for t in targets():
        name = t["asset"][:-4] + ("-dev" if profile == "dev" else "")
        row = {"board": t["board"], "profile": profile, "artifact-name": name}
        if "shield" in t:
            row["shield"] = t["shield"]
        rows.append(row)
    return rows


def validate_matrix(rows, profile):
    require(isinstance(rows, list) and rows and sorted(rows, key=str_key) == sorted(matrix(profile), key=str_key),
            "Build matrix differs from approved targets")


def str_key(row):
    return json.dumps(row, sort_keys=True)


def inspect(data, target, profile, version=None):
    """Reassemble the actual blocks before accepting any build or sidecar claims."""
    init = target["format"] == "elim-v1"
    base, limit = target["appBase"], target["end"]
    require(profile in ("dev", "release"), "Invalid profile")
    require(0 < len(data) <= 2 * (limit - base) and len(data) % 512 == 0, "UF2 length")
    count = len(data) // 512
    image = bytearray()
    for i in range(count):
        block = data[i*512:(i+1)*512]
        expected = (0x0a324655, 0x9e5d5157, 0xa000 if init else 0x2000,
                    base + 256*i, 256, i, count, target["family"])
        require(struct.unpack_from("<8I", block) == expected and block[508:] == b"0o\xb1\x0a",
                f"UF2 block {i} header, address or chip")
        require(block[288:508] == (data[288:508] if init else bytes(220)), "UF2 inconsistent metadata")
        image.extend(block[32:288])
    digest = hashlib.sha256(image).digest()
    if init:
        tag = struct.pack("<I4sHHIIHHII32sI", 0x4d494544, b"ELIM", 1, 64, target["boardId"],
                          target["layoutId"], target["hwRev"], 0, base, len(image), digest, 0)
        require(data[288:508] == tag.ljust(220, b"\0"), "Init manifest or image digest")
        marker = b"ELIDE_TARGET_V2\0"
        expected = struct.pack("<16s8I", marker, target["boardId"], target["layoutId"], target["hwRev"],
                               base, limit-base, target["family"], 0x20000000, 0x20040000)
        require(image.count(marker) == 1 and image.find(expected) >= 0, "Linked Init target")
    sp, pc = struct.unpack_from("<II", image)
    require(0x20000000 < sp <= 0x20040000 and sp % 8 == 0 and pc % 2 and base+8 < pc < base+len(image),
            "Application vectors")
    pos = image.find(MARKER)
    require(pos >= 8 and pos % 4 == 0 and image.count(MARKER) == 1 and pos+RECORD.size <= len(image),
            "Missing or ambiguous product record")
    _, product, board, kind, reported, revision, receiver = RECORD.unpack_from(image, pos)
    require(product.rstrip(b"\0") == target["productId"].encode() and revision == target["hardwareRevision"]
            and board.rstrip(b"\0") == (target["board"] + "/" + target["chip"]).encode()
            and kind.rstrip(b"\0") == profile.encode() and receiver == int(not init)
            and (version is None or reported.rstrip(b"\0") == version.encode()), "Product, revision, profile or version")
    return dict(bytes=len(data), sha256=hashlib.sha256(data).hexdigest(),
                imageBytes=len(image), imageSha256=digest.hex())


def verify_artifact(path, artifact, profile, version):
    """Apply the same binary checks to pull requests and release builds."""
    require(profile == "dev" or (profile == "release" and version), "Release version required")
    for row, target in zip(matrix(profile), targets(), strict=True):
        if row["artifact-name"] == artifact:
            return inspect(path.read_bytes(), target, profile, version or None)
    raise ValueError("Unapproved artifact")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--matrix", choices=["dev", "release"])
    parser.add_argument("--verify", type=Path)
    parser.add_argument("--artifact")
    parser.add_argument("--profile", choices=["dev", "release"])
    parser.add_argument("--version")
    args = parser.parse_args()
    if args.verify:
        print(json.dumps(verify_artifact(args.verify, args.artifact, args.profile, args.version)))
    elif args.matrix:
        import sys
        entries = json.load(sys.stdin)
        validate_matrix(entries, args.matrix)
        print(json.dumps({"include": entries}, separators=(",", ":")))
    else:
        print(json.dumps(targets(), indent=2))
