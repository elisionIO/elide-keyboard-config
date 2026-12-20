"""Version and Release metadata shared by the firmware build and GitHub Actions."""

import argparse
import html
import json
import re

if __package__:
    from .targets import inspect, targets, validate_matrix
else:
    from targets import inspect, targets, validate_matrix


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
    if not all(re.fullmatch(r"[a-f0-9]{40}", sha) for sha in (config_sha, elide_sha)):
        raise ValueError("Expected immutable Config and Elide commits")
    artifacts = []
    if directory is not None:
        validate_matrix(matrix["include"], "release")
        approved = targets()
        if {p.name for p in directory.iterdir()} != {t["asset"] for t in approved}:
            raise ValueError("Unexpected or missing release artifact")
        for target in approved:
            package = directory / target["asset"]
            if package.is_symlink() or not package.is_file():
                raise ValueError("Expected a regular firmware file")
            artifacts.append(dict(target, **inspect(package.read_bytes(), target, "release", version)))
    elif matrix["include"]:
        raise ValueError("Firmware directory required")
    index = {"schema": 1, "version": version, "configCommit": config_sha,
             "elideCommit": elide_sha, "targets": artifacts, "changes": list(changes),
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
        f"Elide {version}\n\n"
        "## 更新日志\n\n" + "\n".join(lines) + "\n\n"
        "Use only a matching hardware revision and bootloader. Older S140 keyboards need an SWD migration. "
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
