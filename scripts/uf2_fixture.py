"""Synthetic one-block packages for host assertions only. Never flash."""
from hashlib import sha256
import struct

from targets import MARKER, RECORD


def fixture(t, profile="release", version="pre-12.2"):
    init = t["role"] == "keyboard"
    base = t["appBase"]
    image = bytearray(256)
    struct.pack_into("<II", image, 0, 0x20040000, base+9)
    RECORD.pack_into(image, 8, MARKER, t["productId"].encode(), (t["board"] + "/" + t["chip"]).encode(),
                     profile.encode(), version.encode(), t["hardwareRevision"], int(not init))
    if init:
        struct.pack_into("<16s8I", image, 152, b"ELIDE_TARGET_V2", t["boardId"], t["layoutId"],
                         t["hwRev"], base, t["end"]-base, t["family"], 0x20000000, 0x20040000)
    block = bytearray(512)
    struct.pack_into("<8I", block, 0, 0x0a324655, 0x9e5d5157, 0xa000 if init else 0x2000,
                     base, 256, 0, 1, t["family"])
    block[32:288] = image
    if init:
        struct.pack_into("<I4sHHIIHHII32sI", block, 288, 0x4d494544, b"ELIM", 1, 64,
                         t["boardId"], t["layoutId"], t["hwRev"], 0, base, 256, sha256(image).digest(), 0)
    struct.pack_into("<I", block, 508, 0x0ab16f30)
    return block
