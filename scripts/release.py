"""Version and Release metadata shared by the firmware build and GitHub Actions."""

import argparse
import hashlib
import html
import json
import re
import struct
from pathlib import Path


def version_for(event, version, run, attempt):
    if event == "pull_request":
        return "", ""
    if event == "push":
        if not all(re.fullmatch(r"[1-9][0-9]*", n) for n in (run, attempt)):
            raise ValueError("Expected a positive run number and attempt")
        version = tag = f"pre-{run}.{attempt}"
    elif event == "workflow_dispatch":
        if not re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", version):
            raise ValueError("Expected MAJOR.MINOR.PATCH without leading zeroes")
        tag = "v" + version
    else:
        raise ValueError("Unexpected event")
    if len(version) > 15:
        raise ValueError("DeviceInfo.firmware_version can hold 15 ASCII characters")
    return version, tag


def release_notes(version, config_sha, elide_sha, matrix, directory, changes=(), history=()):
    """Keep the machine-readable index in the body. Attach only the UF2 files."""
    targets = []
    for item in matrix["include"]:
        asset = item["artifact-name"] + ".uf2"
        data = (directory / asset).read_bytes()
        target = {
            "board": item["board"],
            "asset": asset,
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        }
        if item.get("shield") == "ph60_sc2_evo":
            # The first UF2 block carries the same ELIM manifest as all other blocks.
            # Init GET_APP_INFO reports this padded image digest, not the UF2 digest.
            board, layout, rev, base, length, digest = struct.unpack_from(
                "<IIH2xII32s", data, 32 + 256 + 4 + 8)
            target.update(role="keyboard", shield=item["shield"], format="elim-v1",
                          policy="open", boardId=board, layoutId=layout, hwRev=rev,
                          appBase=base, imageBytes=length, imageSha256=digest.hex())
        elif item["board"] == "elide_receiver" and not item.get("shield"):
            target.update(role="receiver", format="uf2")
        else:
            raise ValueError("Define how Link identifies the new firmware target")
        targets.append(target)
    index = {"schema": 1, "version": version, "configCommit": config_sha,
             "elideCommit": elide_sha, "targets": targets, "changes": list(changes),
             "history": list(history)}
    lines = []
    for change in changes:
        title = html.escape(change["subject"]).replace("@", "&#64;")
        title = re.sub(r"([\\`*_\[\]~|])", r"\\\1", title)
        lines.append("- " + title + " (" + change["sha"][:8] + ")")
    if not lines:
        lines.append("- 本次发布未提供更新说明。")
    payload = json.dumps(index, separators=(",", ":"), ensure_ascii=False)
    payload = payload.replace("<", r"\u003c").replace(">", r"\u003e")
    return (
        f"Elide {version} for PH60 SC2 EVO and Elide Receiver.\n\n"
        "## 更新日志\n\n" + "\n".join(lines) + "\n\n"
        "EVO requires Init layout 0x00020002. Older S140 keyboards need an SWD migration. "
        "The receiver uses its own bootloader. Open packages are unsigned.\n\n"
        f"Config `{config_sha}` · Elide `{elide_sha}`\n\n"
        f"<!-- elide-ota-v1\n{payload}\n-->\n"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--event", required=True)
    parser.add_argument("--version", default="")
    parser.add_argument("--run", required=True)
    parser.add_argument("--attempt", required=True)
    args = parser.parse_args()
    try:
        version, tag = version_for(args.event, args.version, args.run, args.attempt)
    except ValueError as exc:
        parser.error(str(exc))
    print(f"version={version}")
    print(f"tag={tag}")


if __name__ == "__main__":
    main()
