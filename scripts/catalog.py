#!/usr/bin/env python3
"""Maintain the OTA catalog (releases.json and firmware/) on the releases branch.

Standard library only.

- dev entries are keyed by source (a PR number or main) and only the highest
  run is kept per source;
- release entries are keyed by version, and an existing version is replaced
  only with --allow-overwrite;
- at most eight dev entries are kept, the oldest by createdAt are evicted;
- before writing, the catalog is checked: entry count, field constraints, file
  size and sha256, and no orphan files under firmware/.

Prints one line of JSON to stdout: changed, dryRun, tag, deleteTags, entry,
addFiles, removeFiles. A failed check exits non-zero without writing
releases.json.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = 1
POLICY = "open"
MAX_RELEASES = 128
MAX_DEV_ENTRIES = 8
MAX_VERSION_LENGTH = 64
BOARD_FRAGMENT = (
    Path(__file__).resolve().parents[1]
    / "boards/elisionio/eio_core_v1/eio_core_v1_bootloader.dtsi"
)


def read_board(fragment=BOARD_FRAGMENT):
    """Read the board identity and application slot the catalog accepts packages for."""
    text = re.sub(r"/\*[^*]*\*+(?:[^/*][^*]*\*+)*/|//[^\n]*", " ", fragment.read_text(encoding="utf-8"))
    node = re.search(r"elide_bootloader:\s*bootloader\s*\{([^}]*)\}", text)
    app = re.search(
        r"app_partition:\s*partition@[0-9a-f]+\s*\{[^}]*reg\s*=\s*<\s*0x([0-9a-f]+)\s+0x([0-9a-f]+)\s*>",
        text,
    )
    if not node or not app:
        raise CatalogError(f"{fragment} has no bootloader node or application partition")
    cells = {
        key.replace("-", "_"): int(value, 16)
        for key, value in re.findall(r"([a-z0-9-]+)\s*=\s*<\s*0x([0-9a-f]+)\s*>", node.group(1))
    }
    keyboard = (fragment.parents[2] / "shields/ph60_sc2_evo/bootloader.dtsi").read_text(encoding="utf-8")
    cells.update({key.replace("-", "_"): int(value, 16)
                  for key, value in re.findall(r"(keyboard-id|hw-rev)\s*=\s*<\s*0x([0-9a-f]+)\s*>", keyboard)})
    if not {"controller_id", "keyboard_id", "hw_rev", "layout_id"} <= cells.keys():
        raise CatalogError(f"{fragment} does not state the board identity")
    return {
        "board_id": (cells["controller_id"] << 16) | cells["keyboard_id"],
        "hw_rev": cells["hw_rev"],
        "layout_id": cells["layout_id"],
        "app_base": int(app.group(1), 16),
        "app_end": int(app.group(1), 16) + int(app.group(2), 16),
    }


BOARD = read_board()
EIO_BOARD_ID = BOARD["board_id"]
EIO_HW_REV = BOARD["hw_rev"]
EIO_LAYOUT_ID = BOARD["layout_id"]
MAX_PACKAGE_BYTES = (BOARD["app_end"] - BOARD["app_base"]) // 256 * 512

FILE_RE = re.compile(r"^firmware/[A-Za-z0-9][A-Za-z0-9_.-]*[.]uf2$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")
RELEASE_VERSION_RE = re.compile(r"^[0-9]+[.][0-9]+[.][0-9]+$")
DEV_VERSION_RE = re.compile(r"^dev[.](?:([0-9]+)|(main))[.]([0-9]+)$")
REQUIRED_KEYS = (
    "version", "channel", "policy", "boardId", "hwRev", "layoutId", "bytes",
    "sha256", "file", "imageSha256", "elideCommit",
    "configCommit", "profile", "createdAt",
)


class CatalogError(Exception):
    """The catalog does not satisfy the spec; main() turns it into a non-zero exit."""


def parse_dev(version):
    """Return (source, run) for a dev version, else None. Source is a PR number or main."""
    match = DEV_VERSION_RE.match(version or "")
    if not match:
        return None
    return (match.group(1) or match.group(2)), int(match.group(3))


def tag_of(entry):
    if entry["channel"] == "dev":
        source, run = parse_dev(entry["version"])
        return f"dev-pr{source}-run{run}" if source.isdigit() else f"dev-main-run{run}"
    return f"v{entry['version']}"


def file_of(channel, version):
    if channel == "dev":
        source, run = parse_dev(version)
        name = f"elide-ph60-sc2-evo-dev-pr{source}-run{run}" if source.isdigit() else f"elide-ph60-sc2-evo-dev-main-run{run}"
    else:
        name = f"elide-ph60-sc2-evo-{version}"
    return f"firmware/{name}.uf2"


def check_entry(entry):
    for key in REQUIRED_KEYS:
        if key not in entry:
            raise CatalogError(f"entry is missing field {key}: {entry.get('version')!r}")
    version = entry["version"]
    if not isinstance(version, str) or not version or len(version) > MAX_VERSION_LENGTH:
        raise CatalogError(f"invalid version: {version!r}")
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in version):
        raise CatalogError(f"version contains control characters: {version!r}")
    channel = entry["channel"]
    if channel not in ("dev", "release"):
        raise CatalogError(f"invalid channel: {channel!r}")
    if channel == "dev" and parse_dev(version) is None:
        raise CatalogError(f"invalid dev version: {version!r}")
    if channel == "release" and not RELEASE_VERSION_RE.match(version):
        raise CatalogError(f"invalid release version: {version!r}")
    if entry["policy"] not in ("open", "signed", "keyed"):
        raise CatalogError(f"invalid policy: {entry['policy']!r}")
    for key in ("boardId", "hwRev", "layoutId", "bytes"):
        value = entry[key]
        if isinstance(value, bool) or not isinstance(value, int):
            raise CatalogError(f"{key} must be an integer: {value!r}")
    size = entry["bytes"]
    if size <= 0 or size % 512 or size > MAX_PACKAGE_BYTES:
        raise CatalogError(f"invalid bytes: {size}")
    for key in ("sha256", "imageSha256"):
        if not isinstance(entry[key], str) or not SHA_RE.match(entry[key]):
            raise CatalogError(f"invalid {key}: {entry[key]!r}")
    for key in ("elideCommit", "configCommit"):
        if not isinstance(entry[key], str) or not COMMIT_RE.match(entry[key]):
            raise CatalogError(f"invalid {key}: {entry[key]!r}")
    if entry["profile"] not in ("dev", "release"):
        raise CatalogError(f"invalid profile: {entry['profile']!r}")
    if not FILE_RE.match(entry["file"]):
        raise CatalogError(f"invalid file: {entry['file']!r}")
    try:
        datetime.fromisoformat(entry["createdAt"])
    except (TypeError, ValueError):
        raise CatalogError(f"invalid createdAt: {entry['createdAt']!r}") from None


def check_state(root, entries, pending_add=(), pending_remove=()):
    """Validate the resulting catalog; pending_* lets --dry-run skip files not on disk yet."""
    if len(entries) > MAX_RELEASES:
        raise CatalogError(f"the catalog has {len(entries)} entries, the limit is {MAX_RELEASES}")
    referenced = set()
    for entry in entries:
        check_entry(entry)
        referenced.add(entry["file"])
        if entry["file"] in pending_add:
            continue
        path = root / entry["file"]
        if not path.is_file():
            raise CatalogError(f"file referenced by the catalog is missing: {entry['file']}")
        data = path.read_bytes()
        if len(data) != entry["bytes"]:
            raise CatalogError(f"{entry['file']} is {len(data)} bytes, the catalog says {entry['bytes']}")
        if hashlib.sha256(data).hexdigest() != entry["sha256"]:
            raise CatalogError(f"{entry['file']} does not match the sha256 in the catalog")
    firmware = root / "firmware"
    if firmware.is_dir():
        for path in sorted(firmware.rglob("*")):
            if not path.is_file():
                continue
            relative = path.relative_to(root).as_posix()
            if relative not in referenced and relative not in pending_remove:
                raise CatalogError(f"orphan file under firmware/: {relative}")


def load_entries(root):
    path = root / "releases.json"
    if not path.is_file():
        return []
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise CatalogError(f"releases.json is not valid JSON: {error}") from None
    if not isinstance(document, dict) or document.get("schema") != SCHEMA:
        raise CatalogError(f"releases.json must have schema {SCHEMA}")
    entries = document.get("releases")
    if not isinstance(entries, list):
        raise CatalogError("releases.json has no releases array")
    for entry in entries:
        if not isinstance(entry, dict):
            raise CatalogError("every releases entry must be an object")
        check_entry(entry)
    return entries


def write_catalog(root, entries):
    ordered = sorted(
        entries,
        key=lambda item: (datetime.fromisoformat(item["createdAt"]), item["version"]),
        reverse=True,
    )
    document = {"schema": SCHEMA, "releases": ordered}
    with (root / "releases.json").open("w", encoding="utf-8") as handle:
        json.dump(document, handle, indent=2, ensure_ascii=False)
        handle.write("\n")


def build_entry(args, package_bytes, sidecar):
    digest = hashlib.sha256(package_bytes).hexdigest()
    if sidecar.get("uf2_sha256") != digest:
        raise CatalogError("sidecar uf2_sha256 does not match the package file")
    if sidecar.get("mode") != POLICY:
        raise CatalogError(f"sidecar mode must be {POLICY}")
    board = (sidecar.get("board_id"), sidecar.get("hw_rev"), sidecar.get("layout_id"))
    if board != (EIO_BOARD_ID, EIO_HW_REV, EIO_LAYOUT_ID):
        raise CatalogError(f"only PH60 SC2 EVO application packages are accepted, the sidecar reports {board}")
    return {
        "version": args.version,
        "channel": args.channel,
        "policy": POLICY,
        "boardId": sidecar.get("board_id"),
        "hwRev": sidecar.get("hw_rev"),
        "layoutId": sidecar.get("layout_id"),
        "bytes": len(package_bytes),
        "sha256": digest,
        "file": file_of(args.channel, args.version),
        "imageSha256": sidecar.get("image_sha256"),
        "elideCommit": args.elide_commit,
        "configCommit": args.config_commit,
        "profile": args.profile,
        "createdAt": args.created_at or datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def run(args):
    root = args.root
    package_bytes = args.package.read_bytes()
    try:
        sidecar = json.loads(args.sidecar.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise CatalogError(f"sidecar is not valid JSON: {error}") from None
    entry = build_entry(args, package_bytes, sidecar)
    check_entry(entry)

    entries = load_entries(root)
    remove_files = set()
    delete_tags = []
    changed = True

    if args.channel == "dev":
        source, run_number = parse_dev(args.version)
        previous = [
            item for item in entries
            if item["channel"] == "dev" and parse_dev(item["version"])[0] == source
        ]
        if previous:
            old = max(previous, key=lambda item: parse_dev(item["version"])[1])
            if run_number < parse_dev(old["version"])[1]:
                changed = False
                entry = old
            else:
                entries.remove(old)
                remove_files.add(old["file"])
                delete_tags.append(tag_of(old))
        if changed:
            entries.append(entry)
    else:
        previous = [
            item for item in entries
            if item["channel"] == "release" and item["version"] == args.version
        ]
        if previous and not args.allow_overwrite:
            raise CatalogError(f"release {args.version} already exists; pass --allow-overwrite to replace it")
        for old in previous:
            entries.remove(old)
            remove_files.add(old["file"])
            delete_tags.append(tag_of(old))
        entries.append(entry)

    if changed:
        remove_files.discard(entry["file"])
        dev_entries = [item for item in entries if item["channel"] == "dev"]
        overflow = len(dev_entries) - MAX_DEV_ENTRIES
        if overflow > 0:
            candidates = [item for item in dev_entries if item is not entry]
            candidates.sort(key=lambda item: (datetime.fromisoformat(item["createdAt"]), item["version"]))
            for old in candidates[:overflow]:
                entries.remove(old)
                remove_files.add(old["file"])
                delete_tags.append(tag_of(old))

    result = {
        "changed": changed,
        "dryRun": args.dry_run,
        "tag": tag_of(entry),
        "deleteTags": sorted(set(delete_tags)),
        "entry": entry,
        "addFiles": [entry["file"]] if changed else [],
        "removeFiles": sorted(remove_files),
    }

    if args.dry_run:
        pending_add = {entry["file"]} if changed else set()
        check_state(root, entries, pending_add=pending_add, pending_remove=remove_files)
        print(json.dumps(result))
        return 0
    if not changed:
        print(json.dumps(result))
        return 0

    for relative in sorted(remove_files):
        path = root / relative
        if path.is_file():
            path.unlink()
    target = root / entry["file"]
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(package_bytes)
    check_state(root, entries)
    write_catalog(root, entries)
    print(json.dumps(result))
    return 0


def parse_args(argv):
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--root", type=Path, required=True, help="root of the releases branch working tree")
    parser.add_argument("--package", type=Path, required=True, help="the .uf2 to publish")
    parser.add_argument("--sidecar", type=Path, required=True, help="the .uf2.json sidecar written next to the package")
    parser.add_argument("--channel", choices=("dev", "release"), required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--profile", choices=("dev", "release"), required=True)
    parser.add_argument("--elide-commit", required=True)
    parser.add_argument("--config-commit", required=True)
    parser.add_argument("--created-at", help="ISO 8601 timestamp; defaults to the current UTC time")
    parser.add_argument("--allow-overwrite", action="store_true", help="replace an existing release entry with the same version")
    parser.add_argument("--dry-run", action="store_true", help="print the planned changes without writing files")
    return parser.parse_args(argv)


def main(argv=None):
    try:
        return run(parse_args(argv))
    except (CatalogError, OSError) as error:
        print(f"catalog: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
