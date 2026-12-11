# 固件 Action 编译与 OTA 目录 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在 eio-keyboard-config 里加一条 GitHub Actions 流水线：编译 elide 固件、打出 PH Lite 应用包，并把 dev 与 release 包发布成键盘 OTA 能 fetch 的目录。

**Architecture:** 三个 job。`matrix` 用 yq 读 `build.yaml` 生成矩阵；`build` 在裸 ubuntu-24.04 runner 上装 Zephyr SDK、west 构建、打包并只上传 `package` artifact；`publish` 串行写 `releases` 分支（单 commit + force-push）并建 GitHub Release。目录维护规则全部收在 `scripts/catalog.py`。

**Tech Stack:** GitHub Actions、yq、Zephyr SDK 1.0.1、west 1.5.0、nanopb（protobuf 5.29.6 / grpcio-tools 1.68.0 / grpcio 1.86.0）、elide-init 的 `pack_app.py` 与 `verify_app.py`、Python 3.12。

规格：`docs/superpowers/specs/2026-12-10-firmware-build-actions-design.md`。

## Global Constraints

- 仓库只放板级数据与 CI 编排，不放应用逻辑；不改 elide / elide-init / elide-link。
- 包策略固定 `open`，不引入任何签名密钥。
- 版本锁定（规格 §6.4）：`ubuntu-24.04`、Python `3.12`、`west==1.5.0`、`protobuf==5.29.6`、`grpcio-tools==1.68.0`、`grpcio==1.86.0`、Zephyr SDK 1.0.1、五个 action 固定到 commit SHA。
- `releases` 分支只由 workflow 写：单 commit、force-push，只含 `releases.json` 与 `firmware/*.app.uf2`。
- 最终文件收敛（规格 §6.5）：发布面只有 `releases.json`、`firmware/*.app.uf2`（`releases` 分支）与 GitHub Release 上的 `.app.uf2`；CI 只上传 `package` artifact（包 + sidecar + `build-meta.json`），不传 `zephyr.uf2`、`footprint.json`、`verify-report.json`。
- `scripts/catalog.py` 与 `scripts/test_catalog.py` 只用标准库。
- 仓库公开与 `EIO_READ_TOKEN` secret 由维护者在 GitHub 上手动完成，CI 只假设它们已就绪。
- 改动先给产品负责人审阅，未经同意不提交、不推送。

---

### Task 1: 目录维护脚本与回归测试

**Files:**
- Create: `scripts/test_catalog.py`
- Create: `scripts/catalog.py`

**Interfaces:**
- Consumes: `pack_app.py` 写出的 sidecar（`uf2_sha256`、`image_sha256`、`mode`、`board_id`、`hw_rev`、`layout_id`）与 `.app.uf2` 文件本身。
- Produces: `catalog.main(argv=None) -> int`；向 stdout 打印一行 JSON `{"changed", "dryRun", "tag", "deleteTags", "entry", "addFiles", "removeFiles"}`；`tag_of(entry)`、`file_of(channel, version)`、`parse_dev(version)` 供测试与后续任务引用。

- [ ] **Step 1: 写测试**

```python
#!/usr/bin/env python3
"""Local regression tests for catalog.py.

Run: python scripts/test_catalog.py
"""

import contextlib
import hashlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import catalog


def make_package(directory, name, size=2048):
    data = bytes((index * 7 + 3) % 256 for index in range(size))
    package = directory / name
    package.write_bytes(data)
    sidecar = Path(str(package) + ".json")
    sidecar.write_text(
        json.dumps(
            {
                "uf2_sha256": hashlib.sha256(data).hexdigest(),
                "image_sha256": hashlib.sha256(name.encode()).hexdigest(),
                "mode": "open",
                "board_id": catalog.PH_LITE_BOARD_ID,
                "hw_rev": catalog.PH_LITE_HW_REV,
                "layout_id": catalog.PH_LITE_LAYOUT_ID,
                "build_id": "test",
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return package, sidecar


class CatalogTest(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.base = Path(holder.name)
        self.root = self.base / "releases"
        self.root.mkdir()
        self.pkg_dir = self.base / "pkg"
        self.pkg_dir.mkdir()
        self.package, self.sidecar = make_package(self.pkg_dir, "elide-ph-evo.app.uf2")

    def run_catalog(self, version, *, channel="dev", profile="dev", allow_overwrite=False,
                    created_at=None, dry_run=False):
        argv = [
            "--root", str(self.root),
            "--package", str(self.package),
            "--sidecar", str(self.sidecar),
            "--channel", channel,
            "--version", version,
            "--profile", profile,
            "--elide-commit", "a" * 40,
            "--elide-init-commit", "b" * 40,
            "--config-commit", "c" * 40,
        ]
        if allow_overwrite:
            argv.append("--allow-overwrite")
        if created_at:
            argv += ["--created-at", created_at]
        if dry_run:
            argv.append("--dry-run")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = catalog.main(argv)
        text = out.getvalue().strip()
        return code, (json.loads(text) if text else None), err.getvalue()

    def entries(self):
        return json.loads((self.root / "releases.json").read_text(encoding="utf-8"))["releases"]

    def test_first_dev_entry_creates_catalog(self):
        code, result, _ = self.run_catalog("dev.12.5")
        self.assertEqual(code, 0)
        self.assertTrue(result["changed"])
        self.assertEqual(result["tag"], "dev-pr12-run5")
        self.assertEqual(result["entry"]["file"], "firmware/elide-ph-evo-dev-pr12-run5.app.uf2")
        entries = self.entries()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["version"], "dev.12.5")
        self.assertEqual(entries[0]["bytes"], len(self.package.read_bytes()))
        self.assertTrue((self.root / entries[0]["file"]).is_file())

    def test_main_source_dev_entry(self):
        code, result, _ = self.run_catalog("dev.main.3")
        self.assertEqual(code, 0)
        self.assertEqual(result["tag"], "dev-main-run3")
        self.assertEqual(result["entry"]["file"], "firmware/elide-ph-evo-dev-main-run3.app.uf2")
        self.assertEqual([item["version"] for item in self.entries()], ["dev.main.3"])

    def test_same_source_keeps_latest_run(self):
        self.run_catalog("dev.12.5")
        old_file = self.root / "firmware/elide-ph-evo-dev-pr12-run5.app.uf2"
        code, result, _ = self.run_catalog("dev.12.7")
        self.assertEqual(code, 0)
        self.assertEqual(result["deleteTags"], ["dev-pr12-run5"])
        self.assertFalse(old_file.exists())
        self.assertEqual([item["version"] for item in self.entries()], ["dev.12.7"])

        code, result, _ = self.run_catalog("dev.12.6")
        self.assertEqual(code, 0)
        self.assertFalse(result["changed"])
        self.assertEqual(result["deleteTags"], [])
        self.assertEqual([item["version"] for item in self.entries()], ["dev.12.7"])
        self.assertTrue((self.root / "firmware/elide-ph-evo-dev-pr12-run7.app.uf2").is_file())

    def test_dev_eviction_keeps_eight(self):
        result = None
        for index in range(1, 10):
            code, result, _ = self.run_catalog(
                f"dev.{index}.1", created_at=f"2026-12-10T00:{index:02d}:00+00:00"
            )
            self.assertEqual(code, 0)
        versions = [item["version"] for item in self.entries()]
        self.assertEqual(len(versions), 8)
        self.assertNotIn("dev.1.1", versions)
        self.assertIn("dev.9.1", versions)
        self.assertFalse((self.root / "firmware/elide-ph-evo-dev-pr1-run1.app.uf2").exists())
        self.assertIn("dev-pr1-run1", result["deleteTags"])

    def test_release_overwrite_requires_flag(self):
        code, _, _ = self.run_catalog("0.2.0", channel="release", profile="release")
        self.assertEqual(code, 0)
        code, _, err = self.run_catalog("0.2.0", channel="release", profile="release")
        self.assertEqual(code, 1)
        self.assertIn("already exists", err)
        self.assertEqual(len(self.entries()), 1)
        code, result, _ = self.run_catalog(
            "0.2.0", channel="release", profile="release", allow_overwrite=True
        )
        self.assertEqual(code, 0)
        self.assertTrue(result["changed"])
        self.assertEqual(result["deleteTags"], ["v0.2.0"])
        self.assertEqual(len(self.entries()), 1)

    def test_selfcheck_rejects_orphan_file(self):
        self.run_catalog("dev.12.5")
        before = (self.root / "releases.json").read_text(encoding="utf-8")
        (self.root / "firmware" / "stray.app.uf2").write_bytes(b"x" * 512)
        code, _, err = self.run_catalog("dev.13.1")
        self.assertEqual(code, 1)
        self.assertIn("orphan file", err)
        self.assertEqual((self.root / "releases.json").read_text(encoding="utf-8"), before)

    def test_dry_run_touches_nothing(self):
        code, result, _ = self.run_catalog("dev.12.5", dry_run=True)
        self.assertEqual(code, 0)
        self.assertTrue(result["dryRun"])
        self.assertFalse((self.root / "releases.json").exists())
        self.assertFalse((self.root / "firmware").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
```

- [ ] **Step 2: 运行测试确认失败**

Run: `python scripts/test_catalog.py`
Expected: FAIL，`ModuleNotFoundError: No module named 'catalog'`

- [ ] **Step 3: 写实现**

```python
#!/usr/bin/env python3
"""Maintain the OTA catalog (releases.json and firmware/) on the releases branch.

Standard library only. The rules and field constraints are documented in
docs/superpowers/specs/2026-12-10-firmware-build-actions-design.md:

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
MAX_PACKAGE_BYTES = 3168 * 512
MAX_VERSION_LENGTH = 64
PH_LITE_BOARD_ID = 0x50480001
PH_LITE_HW_REV = 1
PH_LITE_LAYOUT_ID = 0x10003

FILE_RE = re.compile(r"^firmware/[A-Za-z0-9][A-Za-z0-9_.-]*[.]app[.]uf2$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")
RELEASE_VERSION_RE = re.compile(r"^[0-9]+[.][0-9]+[.][0-9]+$")
DEV_VERSION_RE = re.compile(r"^dev[.](?:([0-9]+)|(main))[.]([0-9]+)$")
REQUIRED_KEYS = (
    "version", "channel", "policy", "boardId", "hwRev", "layoutId", "bytes",
    "sha256", "file", "imageSha256", "elideCommit", "elideInitCommit",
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
        name = f"elide-ph-evo-dev-pr{source}-run{run}" if source.isdigit() else f"elide-ph-evo-dev-main-run{run}"
    else:
        name = f"elide-ph-evo-{version}"
    return f"firmware/{name}.app.uf2"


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
    for key in ("elideCommit", "elideInitCommit", "configCommit"):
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
    if board != (PH_LITE_BOARD_ID, PH_LITE_HW_REV, PH_LITE_LAYOUT_ID):
        raise CatalogError(f"only PH Lite v1 application packages are accepted, the sidecar reports {board}")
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
        "elideInitCommit": args.elide_init_commit,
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
    parser.add_argument("--package", type=Path, required=True, help="the .app.uf2 to publish")
    parser.add_argument("--sidecar", type=Path, required=True, help="the .app.uf2.json written by pack_app.py")
    parser.add_argument("--channel", choices=("dev", "release"), required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--profile", choices=("dev", "release"), required=True)
    parser.add_argument("--elide-commit", required=True)
    parser.add_argument("--elide-init-commit", required=True)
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
```

- [ ] **Step 4: 运行测试确认通过**

Run: `python scripts/test_catalog.py`
Expected: PASS，`Ran 7 tests ... OK`（新增、main 来源、同来源替换、dev 淘汰、release 覆盖、自检失败、dry-run）

- [ ] **Step 5: 提交**

```bash
git add scripts/catalog.py scripts/test_catalog.py
git commit -m "ci: add OTA catalog maintenance script"
```

### Task 2: 构建矩阵与 workflow

**Files:**
- Create: `build.yaml`
- Create: `.github/workflows/build.yml`

**Interfaces:**
- Consumes: Task 1 的 `scripts/catalog.py`（`publish` job 调用它）。
- Produces: `matrix` job 输出 `build_matrix`（JSON）与 `has_valid_build_matrix`；`build` job 只上传 `package` 一个 artifact（接收器不上传）；`publish` job 的 step id `resolve`、`branch`、`catalog` 及其 outputs（`version`、`channel`、`profile`、`title`、`tag`、`changed`、`delete_tags`）。

- [ ] **Step 1: 写 `build.yaml`**

```yaml
# CI filters by event: pull_request and push to main build the dev profile,
# workflow_dispatch builds the release profile.
include:
  - board: ph_eio_config/nrf52840
    profile: dev
    channel: dev
    package: true
    artifact-name: Elide-PH-Evo-dev
  - board: ph_eio_config/nrf52840
    profile: release
    channel: release
    package: true
    artifact-name: Elide-PH-Evo-release
  - board: ph_lite_receiver/nrf52840
    profile: dev
    package: false
    artifact-name: Elide-PH-Lite-Receiver-dev
  - board: ph_lite_receiver/nrf52840
    profile: release
    package: false
    artifact-name: Elide-PH-Lite-Receiver-release
```

- [ ] **Step 2: 写 workflow**

```yaml
name: Build firmware

on:
  pull_request:
  push:
    branches: [main]
  workflow_dispatch:
    inputs:
      version:
        description: Release version, MAJOR.MINOR.PATCH
        required: true
        type: string
      elide-ref:
        description: elide ref to build; default main, pin a SHA or tag for releases
        required: false
        default: main
        type: string
      allow-overwrite:
        description: Replace an existing release with the same version
        required: false
        default: false
        type: boolean

permissions:
  contents: read

jobs:
  matrix:
    name: Fetch build matrix
    runs-on: ubuntu-24.04
    outputs:
      build_matrix: ${{ steps.fetch.outputs.build_matrix }}
      has_valid_build_matrix: ${{ steps.fetch.outputs.has_valid_build_matrix }}
    steps:
      - name: Checkout
        uses: actions/checkout@11d5960a326750d5838078e36cf38b85af677262 # v4
        with:
          persist-credentials: false
      - name: Fetch build matrix
        id: fetch
        env:
          profile: ${{ github.event_name == 'workflow_dispatch' && 'release' || 'dev' }}
        run: |
          set -euo pipefail
          entries=$(yq -oj -I0 '[.include[] | select(.profile == strenv(profile))]' build.yaml)
          matrix_content='{"include":'"$entries"'}'
          if printf '%s' "$matrix_content" | grep -qE '"include":[[:space:]]*\[\]'; then
            echo "::notice file=build.yaml,title=Empty build matrix::build.yaml has no entry with profile=$profile"
            echo "has_valid_build_matrix=false" >> "$GITHUB_OUTPUT"
          else
            echo "build_matrix=$matrix_content" >> "$GITHUB_OUTPUT"
            echo "has_valid_build_matrix=true" >> "$GITHUB_OUTPUT"
            echo "$matrix_content"
          fi

  build:
    name: Build ${{ matrix.artifact-name }}
    needs: matrix
    if: needs.matrix.outputs.has_valid_build_matrix == 'true'
    runs-on: ubuntu-24.04
    concurrency:
      group: build-${{ github.ref }}
      cancel-in-progress: true
    strategy:
      fail-fast: false
      matrix: ${{ fromJson(needs.matrix.outputs.build_matrix) }}
    steps:
      - name: Checkout config
        uses: actions/checkout@11d5960a326750d5838078e36cf38b85af677262 # v4
        with:
          persist-credentials: false

      - name: Checkout elide
        uses: actions/checkout@11d5960a326750d5838078e36cf38b85af677262 # v4
        with:
          repository: elisionIO/elide
          ref: ${{ inputs['elide-ref'] || 'main' }}
          path: elide
          token: ${{ secrets.EIO_READ_TOKEN }}
          persist-credentials: false

      - name: Checkout elide-init
        uses: actions/checkout@11d5960a326750d5838078e36cf38b85af677262 # v4
        with:
          repository: elisionIO/elide-init
          ref: main
          path: elide-init
          token: ${{ secrets.EIO_READ_TOKEN }}
          persist-credentials: false

      - name: Record commits
        id: meta
        run: |
          set -euo pipefail
          echo "elide_commit=$(git -C elide rev-parse HEAD)" >> "$GITHUB_OUTPUT"
          echo "elide_init_commit=$(git -C elide-init rev-parse HEAD)" >> "$GITHUB_OUTPUT"
          echo "config_commit=$GITHUB_SHA" >> "$GITHUB_OUTPUT"

      - name: Set up Python
        uses: actions/setup-python@a26af69be951a213d495a4c3e4e4022e16d87065 # v5
        with:
          python-version: "3.12"

      - name: Install west
        run: pip install west==1.5.0

      - name: Cache Zephyr SDK
        id: sdk
        uses: actions/cache@0057852bfaa89a56745cba8c7296529d2fc39830 # v4
        with:
          path: ${{ runner.temp }}/zephyr-sdk-1.0.1
          key: zephyr-sdk-1.0.1-linux-x86_64

      - name: Download and verify Zephyr SDK
        if: steps.sdk.outputs.cache-hit != 'true'
        run: |
          set -euo pipefail
          base=https://github.com/zephyrproject-rtos/sdk-ng/releases/download/v1.0.1
          sdk="$RUNNER_TEMP/zephyr-sdk-1.0.1"
          work="$RUNNER_TEMP/sdk-work"
          rm -rf "$work"
          mkdir -p "$work/sdk" "$work/tc"
          cd "$work"
          curl -fsSLO "$base/zephyr-sdk-1.0.1_linux-x86_64_minimal.tar.xz"
          curl -fsSLO "$base/toolchain_gnu_linux-x86_64_arm-zephyr-eabi.tar.xz"
          curl -fsSLO "$base/sha256.sum"
          for name in zephyr-sdk-1.0.1_linux-x86_64_minimal.tar.xz toolchain_gnu_linux-x86_64_arm-zephyr-eabi.tar.xz; do
            expected=$(awk -v n="$name" 'substr($2, length($2) - length(n) + 1) == n { print $1; exit }' sha256.sum)
            actual=$(sha256sum "$name" | cut -d' ' -f1)
            if [ -z "$expected" ] || [ "$expected" != "$actual" ]; then
              echo "sha256 mismatch for $name: expected $expected, got $actual" >&2
              exit 1
            fi
            echo "$name sha256 ok"
          done
          tar -xJf zephyr-sdk-1.0.1_linux-x86_64_minimal.tar.xz -C "$work/sdk"
          tar -xJf toolchain_gnu_linux-x86_64_arm-zephyr-eabi.tar.xz -C "$work/tc"
          zdir=$(find "$work/sdk" -type d -path '*/cmake/zephyr' -print -quit)
          test -n "$zdir"
          sdk_root=$(dirname "$(dirname "$zdir")")
          rm -rf "$sdk"
          mv "$sdk_root" "$sdk"
          tc=$(find "$work/tc" -type d -name arm-zephyr-eabi -print -quit)
          test -n "$tc"
          mkdir -p "$sdk/gnu"
          rm -rf "$sdk/gnu/arm-zephyr-eabi"
          mv "$tc" "$sdk/gnu/arm-zephyr-eabi"

      - name: Export Zephyr SDK path
        run: echo "ZEPHYR_SDK_INSTALL_DIR=$RUNNER_TEMP/zephyr-sdk-1.0.1" >> "$GITHUB_ENV"

      - name: Cache west workspace
        uses: actions/cache@0057852bfaa89a56745cba8c7296529d2fc39830 # v4
        with:
          path: |
            .west
            zephyr
            modules
          key: west-${{ hashFiles('elide/west.yml') }}

      - name: West init and update
        run: |
          set -euo pipefail
          if [ ! -d .west ]; then
            west init -l elide
          fi
          west update

      - name: Install Zephyr Python requirements
        run: west packages pip --install

      - name: Pin protobuf and grpcio-tools
        run: pip install protobuf==5.29.6 grpcio-tools==1.68.0 grpcio==1.86.0

      - name: West build
        run: |
          set -euo pipefail
          west build -b "${{ matrix.board }}" -s elide -d "build-${{ matrix.artifact-name }}" -- \
            -DBOARD_ROOT="$GITHUB_WORKSPACE" \
            -DELIDE_PROFILE="${{ matrix.profile }}" \
            -Dnanopb_PROTOC_PATH="$GITHUB_WORKSPACE/modules/lib/nanopb/generator/protoc" \
            -DCMAKE_EXPORT_COMPILE_COMMANDS=ON

      - name: Package application
        if: matrix.package == true
        run: |
          set -euo pipefail
          dir="build-${{ matrix.artifact-name }}"
          mkdir -p "$dir/package"
          python3 elide-init/tools/pack_app.py \
            "$dir/zephyr/zephyr.hex" \
            "$dir/package/elide-ph-evo.app.uf2" \
            --mode open \
            --board elide-init/boards/ph_lite/board.json \
            --build-id "${{ steps.meta.outputs.elide_commit }}"
          python3 elide-init/tools/verify_app.py \
            "$dir/package/elide-ph-evo.app.uf2" \
            --mode open \
            --original "$dir/zephyr/zephyr.hex" \
            --board elide-init/boards/ph_lite/board.json \
            --report "$dir/verify-report.json"

      - name: Write build metadata
        if: matrix.package == true
        env:
          BOARD: ${{ matrix.board }}
          PROFILE: ${{ matrix.profile }}
          CHANNEL: ${{ matrix.channel }}
          ELIDE_COMMIT: ${{ steps.meta.outputs.elide_commit }}
          ELIDE_INIT_COMMIT: ${{ steps.meta.outputs.elide_init_commit }}
          CONFIG_COMMIT: ${{ steps.meta.outputs.config_commit }}
          OUT: build-${{ matrix.artifact-name }}/package/build-meta.json
        run: |
          set -euo pipefail
          python3 - <<'PY'
          import json
          import os
          import pathlib

          meta = {
              "board": os.environ["BOARD"],
              "profile": os.environ["PROFILE"],
              "channel": os.environ["CHANNEL"],
              "elideCommit": os.environ["ELIDE_COMMIT"],
              "elideInitCommit": os.environ["ELIDE_INIT_COMMIT"],
              "configCommit": os.environ["CONFIG_COMMIT"],
              "package": "elide-ph-evo.app.uf2",
          }
          pathlib.Path(os.environ["OUT"]).write_text(
              json.dumps(meta, indent=2) + "\n", encoding="utf-8"
          )
          PY

      - name: Upload package
        if: matrix.package == true
        uses: actions/upload-artifact@ea165f8d65b6e75b540449e92b4886f43607fa02 # v4
        with:
          name: package
          path: build-${{ matrix.artifact-name }}/package
          if-no-files-found: error

  publish:
    name: Publish OTA catalog
    needs: build
    runs-on: ubuntu-24.04
    permissions:
      contents: write
    concurrency:
      group: releases-branch
      cancel-in-progress: false
    env:
      GH_TOKEN: ${{ github.token }}
    steps:
      - name: Checkout config
        uses: actions/checkout@11d5960a326750d5838078e36cf38b85af677262 # v4

      - name: Set up Python
        uses: actions/setup-python@a26af69be951a213d495a4c3e4e4022e16d87065 # v5
        with:
          python-version: "3.12"

      - name: Download package
        uses: actions/download-artifact@d3f86a106a0bac45b974a628896c90dbdf5c8093 # v4
        with:
          name: package
          path: package

      - name: Resolve release metadata
        id: resolve
        env:
          EVENT_NAME: ${{ github.event_name }}
          INPUT_VERSION: ${{ inputs.version }}
          PR_NUMBER: ${{ github.event.pull_request.number }}
          RUN_NUMBER: ${{ github.run_number }}
        run: |
          set -euo pipefail
          if [ "$EVENT_NAME" = "workflow_dispatch" ]; then
            version="$INPUT_VERSION"
            channel=release
            profile=release
            title="v$version"
          elif [ "$EVENT_NAME" = "pull_request" ]; then
            version="dev.$PR_NUMBER.$RUN_NUMBER"
            channel=dev
            profile=dev
            title="dev PR #$PR_NUMBER run $RUN_NUMBER"
          else
            version="dev.main.$RUN_NUMBER"
            channel=dev
            profile=dev
            title="dev main run $RUN_NUMBER"
          fi
          {
            echo "version=$version"
            echo "channel=$channel"
            echo "profile=$profile"
            echo "title=$title"
          } >> "$GITHUB_OUTPUT"
          python3 - <<'PY'
          import json
          import os
          import pathlib

          meta = json.loads(pathlib.Path("package/build-meta.json").read_text(encoding="utf-8"))
          with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as handle:
              print("elide_commit=" + meta["elideCommit"], file=handle)
              print("elide_init_commit=" + meta["elideInitCommit"], file=handle)
              print("config_commit=" + meta["configCommit"], file=handle)
          PY

      - name: Check release tag
        if: steps.resolve.outputs.channel == 'release'
        env:
          VERSION: ${{ steps.resolve.outputs.version }}
          ALLOW_OVERWRITE: ${{ inputs['allow-overwrite'] }}
        run: |
          set -euo pipefail
          tag="v$VERSION"
          if gh release view "$tag" >/dev/null 2>&1 || git ls-remote --exit-code --tags origin "$tag" >/dev/null 2>&1; then
            if [ "$ALLOW_OVERWRITE" != "true" ]; then
              echo "::error::tag $tag already exists; enable allow-overwrite to replace it"
              exit 1
            fi
            echo "tag $tag already exists, allow-overwrite=true: deleting before recreating"
          fi

      - name: Prepare releases branch
        id: branch
        run: |
          set -euo pipefail
          cp scripts/catalog.py "$RUNNER_TEMP/catalog.py"
          if git ls-remote --exit-code --heads origin releases >/dev/null 2>&1; then
            git fetch --depth=1 origin releases:refs/remotes/origin/releases
            git checkout -B releases refs/remotes/origin/releases
            echo "exists=true" >> "$GITHUB_OUTPUT"
          else
            git checkout --orphan releases
            git rm -rf . >/dev/null 2>&1 || true
            echo "exists=false" >> "$GITHUB_OUTPUT"
          fi

      - name: Update catalog
        id: catalog
        env:
          VERSION: ${{ steps.resolve.outputs.version }}
          CHANNEL: ${{ steps.resolve.outputs.channel }}
          PROFILE: ${{ steps.resolve.outputs.profile }}
          ELIDE_COMMIT: ${{ steps.resolve.outputs.elide_commit }}
          ELIDE_INIT_COMMIT: ${{ steps.resolve.outputs.elide_init_commit }}
          CONFIG_COMMIT: ${{ steps.resolve.outputs.config_commit }}
          ALLOW_OVERWRITE: ${{ inputs['allow-overwrite'] }}
        run: |
          set -euo pipefail
          args=(
            --root .
            --package package/elide-ph-evo.app.uf2
            --sidecar package/elide-ph-evo.app.uf2.json
            --channel "$CHANNEL"
            --version "$VERSION"
            --profile "$PROFILE"
            --elide-commit "$ELIDE_COMMIT"
            --elide-init-commit "$ELIDE_INIT_COMMIT"
            --config-commit "$CONFIG_COMMIT"
          )
          if [ "$ALLOW_OVERWRITE" = "true" ]; then
            args+=(--allow-overwrite)
          fi
          python3 "$RUNNER_TEMP/catalog.py" "${args[@]}" | tee catalog-result.json
          python3 - <<'PY'
          import json
          import os
          import pathlib

          result = json.loads(pathlib.Path("catalog-result.json").read_text(encoding="utf-8"))
          with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as handle:
              print("changed=" + ("true" if result["changed"] else "false"), file=handle)
              print("tag=" + result["tag"], file=handle)
              print("delete_tags=" + " ".join(result["deleteTags"]), file=handle)
          PY

      - name: Commit and push catalog
        if: steps.catalog.outputs.changed == 'true'
        env:
          VERSION: ${{ steps.resolve.outputs.version }}
          BRANCH_EXISTS: ${{ steps.branch.outputs.exists }}
        run: |
          set -euo pipefail
          git add -- releases.json firmware
          git -c user.name="github-actions[bot]" \
              -c user.email="41898282+github-actions[bot]@users.noreply.github.com" \
              commit -m "catalog: $VERSION"
          if [ "$BRANCH_EXISTS" = "true" ]; then
            git push --force-with-lease origin releases
          else
            git push -u origin releases
          fi

      - name: Create GitHub Release
        if: steps.catalog.outputs.changed == 'true'
        env:
          TAG: ${{ steps.catalog.outputs.tag }}
          TITLE: ${{ steps.resolve.outputs.title }}
          CHANNEL: ${{ steps.resolve.outputs.channel }}
          DELETE_TAGS: ${{ steps.catalog.outputs.delete_tags }}
        run: |
          set -euo pipefail
          gh release delete "$TAG" --yes --cleanup-tag >/dev/null 2>&1 || true
          git push origin --delete "refs/tags/$TAG" >/dev/null 2>&1 || true
          for old in $DELETE_TAGS; do
            gh release delete "$old" --yes --cleanup-tag >/dev/null 2>&1 || true
            git push origin --delete "refs/tags/$old" >/dev/null 2>&1 || true
          done
          python3 - <<'PY'
          import json
          import pathlib

          entry = json.loads(pathlib.Path("catalog-result.json").read_text(encoding="utf-8"))["entry"]
          lines = [
              "version: " + entry["version"],
              "channel: " + entry["channel"],
              "profile: " + entry["profile"],
              "elide: " + entry["elideCommit"],
              "elide-init: " + entry["elideInitCommit"],
              "config: " + entry["configCommit"],
              "image sha256: " + entry["imageSha256"],
              "package sha256: " + entry["sha256"],
              "bytes: " + str(entry["bytes"]),
          ]
          with open("release-notes.md", "w", encoding="utf-8") as handle:
              for line in lines:
                  print(line, file=handle)
          PY
          git tag "$TAG" "$GITHUB_SHA"
          git push origin "refs/tags/$TAG"
          flags=(--title "$TITLE" --notes-file release-notes.md)
          if [ "$CHANNEL" = "dev" ]; then
            flags+=(--prerelease)
          fi
          gh release create "$TAG" "${flags[@]}" \
            package/elide-ph-evo.app.uf2

      - name: Reconcile
        if: steps.catalog.outputs.changed == 'true'
        env:
          TAG: ${{ steps.catalog.outputs.tag }}
          RECONCILE_DIR: ${{ runner.temp }}/reconcile
        run: |
          set -euo pipefail
          remote=$(git ls-remote origin refs/heads/releases | cut -f1)
          local_head=$(git rev-parse HEAD)
          if [ "$remote" != "$local_head" ]; then
            echo "::error::releases branch HEAD on the remote ($remote) does not match the local commit ($local_head)"
            exit 1
          fi
          rm -rf "$RECONCILE_DIR"
          mkdir -p "$RECONCILE_DIR"
          gh release download "$TAG" --pattern '*.app.uf2' --dir "$RECONCILE_DIR"
          python3 - <<'PY'
          import hashlib
          import json
          import os
          import pathlib

          entry = json.loads(pathlib.Path("catalog-result.json").read_text(encoding="utf-8"))["entry"]
          asset = pathlib.Path(os.environ["RECONCILE_DIR"]) / pathlib.Path(entry["file"]).name
          data = asset.read_bytes()
          if len(data) != entry["bytes"]:
              raise SystemExit(f"release asset size {len(data)} does not match catalog bytes {entry['bytes']}")
          if hashlib.sha256(data).hexdigest() != entry["sha256"]:
              raise SystemExit("release asset sha256 does not match the catalog entry")
          print(f"reconciled {asset.name} ({len(data)} bytes)")
          PY
```

- [ ] **Step 3: 校验 YAML 与矩阵表达式**

```bash
python -c "import yaml,pathlib; d=yaml.safe_load(pathlib.Path('.github/workflows/build.yml').read_text(encoding='utf-8')); print(list(d['jobs']))"
profile=dev yq -oj -I0 '[.include[] | select(.profile == strenv(profile))]' build.yaml
profile=release yq -oj -I0 '[.include[] | select(.profile == strenv(profile))]' build.yaml
```

Expected: 三个 job 名 `matrix`/`build`/`publish`；dev 两条、release 两条。

- [ ] **Step 4: 本地实跑打包链路（与 workflow 第 9 步同一条命令）**

```bash
python ../elide.init/tools/pack_app.py <build>/zephyr/zephyr.hex <out>/elide-ph-evo.app.uf2 \
  --mode open --board ../elide.init/boards/ph_lite/board.json --build-id <elideCommit>
python ../elide.init/tools/verify_app.py <out>/elide-ph-evo.app.uf2 --mode open \
  --original <build>/zephyr/zephyr.hex --board ../elide.init/boards/ph_lite/board.json --report <out>/verify-report.json
```

Expected: 两个命令都退出 0，`<out>/elide-ph-evo.app.uf2.json` 里 `mode` 为 `open`。

- [ ] **Step 5: 提交**

```bash
git add build.yaml .github/workflows/build.yml
git commit -m "ci: build elide firmware and publish OTA catalog"
```

### Task 3: 仓库文档

**Files:**
- Modify: `AGENTS.md`（新增「CI 与 releases 分支」一节）
- Modify: `README.md`（新增「Firmware artifacts and OTA catalog」一节）

**Interfaces:**
- Consumes: Task 2 的触发方式、目录 URL 与保留规则。
- Produces: 无代码接口；只给人看。

- [ ] **Step 1: 在 `AGENTS.md` 的「构建与验证」之后、「AI 注意点」之前插入一节**

```markdown
## CI 与 releases 分支

`.github/workflows/build.yml` 编译 elide 固件并发布 OTA 目录，四件事分开：

| 文件 | 职责 |
| --- | --- |
| `build.yaml` | 构建矩阵：板、profile、是否打包、artifact 名 |
| `.github/workflows/build.yml` | `matrix` 读矩阵；`build` 编译并打包；`publish` 写 `releases` 分支并建 GitHub Release |
| `scripts/catalog.py` | 维护 `releases.json` 与 `firmware/`，只用标准库 |
| `scripts/test_catalog.py` | `catalog.py` 的本地回归测试，`python scripts/test_catalog.py` |

触发方式：`pull_request` 与 `push` 到 `main` 出 dev 包，`workflow_dispatch` 填 `MAJOR.MINOR.PATCH` 出 release 包并建 tag `v<version>`。fork PR 整条跳过。包策略固定 `open`，不涉及签名密钥。

`releases` 分支只由 workflow 写：单 commit、force-push，内容只有 `releases.json` 和 `firmware/*.app.uf2`。不要手动往这个分支提交。

前提：仓库必须是 public（键盘 OTA 走 `raw.githubusercontent.com` 取目录与包），并且仓库 secret 里有 `EIO_READ_TOKEN`（fine-grained PAT，只读 `elisionIO/elide` 与 `elisionIO/elide-init`）。

本仓仍然是板级数据仓库：上面这几个文件是 CI 编排与目录维护，不放应用逻辑。
```

- [ ] **Step 2: 在 `README.md` 的许可声明之前插入一节**

```markdown
## Firmware artifacts and OTA catalog

`.github/workflows/build.yml` builds Elide for both boards and publishes the OTA catalog.

| Trigger | Channel | Version | Tag |
| --- | --- | --- | --- |
| Pull request from this repository | dev | `dev.<PR>.<run>` | `dev-pr<PR>-run<run>` (prerelease) |
| Push to `main` | dev | `dev.main.<run>` | `dev-main-run<run>` (prerelease) |
| Manual `workflow_dispatch` | release | `MAJOR.MINOR.PATCH` | `v<version>` |

Run a release from the Actions tab: open the workflow, choose **Run workflow**, fill in `version`
(`MAJOR.MINOR.PATCH`), optionally `elide-ref` (default `main`; pin a SHA or tag for a release) and
`allow-overwrite` to replace an existing version. Pull requests from forks are skipped entirely.

Packages use the `open` policy, so no signing key is involved. The catalog and the packages live on
the `releases` branch, which only the workflow writes:

- Catalog: `https://raw.githubusercontent.com/elisionIO/eio-keyboard-config/releases/releases.json`
- Package: `https://raw.githubusercontent.com/elisionIO/eio-keyboard-config/releases/firmware/<name>.app.uf2`
- Downloads: `https://github.com/elisionIO/eio-keyboard-config/releases`

The catalog is schema 1 and stays readable by the current Elide updater. It adds `channel`,
`imageSha256`, `elideCommit`, `elideInitCommit`, `configCommit`, `profile` and `createdAt`; the
updater ignores unknown keys. Dev entries keep only the latest run per source (a pull request number
or `main`) with at most eight in total, while releases are kept forever.

The repository must be public for the catalog URLs to resolve, and the `EIO_READ_TOKEN` secret must
exist so the workflow can check out `elisionIO/elide` and `elisionIO/elide-init`.
```

- [ ] **Step 3: 提交**

```bash
git add AGENTS.md README.md
git commit -m "docs: describe firmware CI and OTA catalog"
```

### Task 4: 首次运行与验收

**Files:**
- 无文件改动；只跑命令与看 CI。

**Interfaces:**
- Consumes: Task 1–3 的产物，以及维护者手动完成的仓库公开与 `EIO_READ_TOKEN`。
- Produces: 验收结论。

- [ ] **Step 1: 跑回归测试**

Run: `python scripts/test_catalog.py`
Expected: `Ran 7 tests ... OK`

- [ ] **Step 2: 在 GitHub 上完成两个前置条件**

把 `eio-keyboard-config` 设为 public；建 fine-grained PAT `EIO_READ_TOKEN`（只读 `elisionIO/elide` 与 `elisionIO/elide-init`，Contents: Read），存进仓库 Actions secret。

- [ ] **Step 3: 开一个同仓 PR，触发 dev 路径**

Expected: `matrix` → `build`（两个板）→ `publish` 全绿；`releases` 分支出现 `releases.json` 与 `firmware/elide-ph-evo-dev-pr<PR>-run<run>.app.uf2`；Releases 页出现同名 prerelease。

- [ ] **Step 4: 校验目录可跨域取到**

```bash
curl -s -o /dev/null -D - -H 'Origin: https://example.com' \
  'https://raw.githubusercontent.com/elisionIO/eio-keyboard-config/releases/releases.json'
```

Expected: 200，响应头带 `access-control-allow-origin: *`。

- [ ] **Step 5: 合并到 `main`，确认 main 路径**

Expected: 出现 `dev.main.<run>` 条目与 `dev-main-run<run>` prerelease。

- [ ] **Step 6: release 路径留到第一次真发版**

Actions → Run workflow，填 `version`（`MAJOR.MINOR.PATCH`），`elide-ref` 建议填具体 SHA 或 tag。Expected: tag `v<version>`、正式 Release、目录里出现 release 条目。
