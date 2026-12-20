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
from uf2_fixture import fixture


def make_package(directory, name, profile='dev'):
    data = fixture(catalog.TARGET, profile, '0.2.0')
    package = directory / name
    package.write_bytes(data)
    sidecar = Path(str(package) + ".json")
    sidecar.write_text(
        json.dumps(
            {
                "uf2_sha256": hashlib.sha256(data).hexdigest(),
                "image_sha256": hashlib.sha256(data[32:288]).hexdigest(),
                "mode": "open",
                "board_id": catalog.EIO_BOARD_ID,
                "hw_rev": catalog.EIO_HW_REV,
                "layout_id": catalog.EIO_LAYOUT_ID,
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
        self.package, self.sidecar = make_package(self.pkg_dir, "elide-ph60-sc2-evo.uf2")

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
        self.assertEqual(result["entry"]["file"], "firmware/elide-ph60-sc2-evo-dev-pr12-run5.uf2")
        entries = self.entries()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["version"], "dev.12.5")
        self.assertEqual(entries[0]["bytes"], len(self.package.read_bytes()))
        self.assertTrue((self.root / entries[0]["file"]).is_file())

    def test_main_source_dev_entry(self):
        code, result, _ = self.run_catalog("dev.main.3")
        self.assertEqual(code, 0)
        self.assertEqual(result["tag"], "dev-main-run3")
        self.assertEqual(result["entry"]["file"], "firmware/elide-ph60-sc2-evo-dev-main-run3.uf2")
        self.assertEqual([item["version"] for item in self.entries()], ["dev.main.3"])

    def test_same_source_keeps_latest_run(self):
        self.run_catalog("dev.12.5")
        old_file = self.root / "firmware/elide-ph60-sc2-evo-dev-pr12-run5.uf2"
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
        self.assertTrue((self.root / "firmware/elide-ph60-sc2-evo-dev-pr12-run7.uf2").is_file())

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
        self.assertFalse((self.root / "firmware/elide-ph60-sc2-evo-dev-pr1-run1.uf2").exists())
        self.assertIn("dev-pr1-run1", result["deleteTags"])

    def test_rejects_tampering_even_with_matching_file_hash(self):
        data = bytearray(self.package.read_bytes())
        data[304] ^= 1
        self.package.write_bytes(data)
        sidecar = json.loads(self.sidecar.read_bytes())
        sidecar["uf2_sha256"] = hashlib.sha256(data).hexdigest()
        self.sidecar.write_text(json.dumps(sidecar))
        self.assertEqual(self.run_catalog("dev.main.2")[0], 1)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_release_overwrite_requires_flag(self):
        self.package, self.sidecar = make_package(self.pkg_dir, self.package.name, "release")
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
        (self.root / "firmware" / "stray.uf2").write_bytes(b"x" * 512)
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
