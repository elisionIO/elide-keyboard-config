"""Run with python3 scripts/test_release.py."""

import hashlib
import json
import struct
import tempfile
import unittest
from pathlib import Path

from release import release_notes, version_for


class ReleaseTest(unittest.TestCase):
    def test_pr_never_gets_a_tag(self):
        self.assertEqual(version_for("pull_request", "1.2.3", "3", "2"), ("", ""))

    def test_preview_retry_has_a_new_tag(self):
        self.assertEqual(version_for("push", "", "12", "1"), ("pre-12.1", "pre-12.1"))
        self.assertEqual(version_for("push", "", "12", "2"), ("pre-12.2", "pre-12.2"))

    def test_manual_release(self):
        self.assertEqual(version_for("workflow_dispatch", "0.5.0", "13", "1"), ("0.5.0", "v0.5.0"))

    def test_invalid_version(self):
        for version in ["", "1", "v1.2.3", "01.2.3", "1.0.0\n", "1.2.3-pre", "123456789123.2.3"]:
            with self.subTest(version=version), self.assertRaises(ValueError):
                version_for("workflow_dispatch", version, "1", "1")

    def test_unknown_event_and_invalid_run(self):
        with self.assertRaises(ValueError):
            version_for("issue_comment", "", "1", "1")
        for run in ["0", "-1", "2.2", "x", "999999999999999"]:
            with self.assertRaises(ValueError):
                version_for("push", "", run, "1")

    def test_changelog_filters_channel_and_uses_titles_only(self):
        from changelog import subjects
        head = "c"*40
        def item(sha, preview):
            return {"draft": False, "prerelease": preview, "body": "<!-- elide-ota-v1\n" +
                    json.dumps({"schema": 1, "configCommit": sha}) + "\n-->"}
        def api(path):
            if "/releases?" in path:
                return [item("a"*40, True), item("b"*40, False)]
            self.assertTrue(path.endswith("b"*40 + "..." + head))
            return {"status": "ahead", "commits": [
                {"sha": "d"*40, "commit": {"message": "First"}},
                {"sha": head, "commit": {"message": "Last\n\nHidden body"}}]}
        self.assertEqual(subjects("x/y", head, False, api), [
            {"sha": head, "subject": "Last"}, {"sha": "d"*40, "subject": "First"}])
        self.assertEqual(subjects("x/y", "a"*40, True, api), [])

    def test_first_release_escapes_markdown_and_index(self):
        from changelog import subjects
        sha = "a"*40
        def api(path):
            if "/releases?" in path:
                return []
            return {"sha": sha, "commit": {"message": "Fix <button> --> @owner\nbody"}}
        changes = subjects("x/y", sha, True, api)
        text = release_notes("pre-1.1", sha, "b"*40, {"include": []}, None, changes)
        self.assertIn("## 更新日志", text)
        self.assertIn("Fix &lt;button&gt;", text)
        self.assertEqual(text.count("-->"), 1)
        self.assertEqual(json.loads(text.split("<!-- elide-ota-v1\n")[1].split("\n-->")[0])["changes"], changes)

    def test_index_separates_receiver_from_init_and_distinguishes_hashes(self):
        matrix = {"include": [
            {"board": "elide_receiver", "artifact-name": "rx"},
            {"board": "eio_core_v1", "shield": "ph60_sc2_evo", "artifact-name": "evo"},
        ]}
        block = bytearray(512)
        digest = hashlib.sha256(b"image").digest()
        struct.pack_into("<I4sHHIIHHII32sI", block, 288, 0x4d494544, b"ELIM", 1, 64,
                         0x45490001, 0x20002, 1, 0, 0x1000, 256, digest, 0)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "rx.uf2").write_bytes(bytes(512))
            (root / "evo.uf2").write_bytes(block)
            notes = release_notes("pre-12.2", "a"*40, "b"*40, matrix, root)
        index = json.loads(notes.split("<!-- elide-ota-v1\n")[1].split("\n-->")[0])
        self.assertEqual(index["version"], "pre-12.2")
        self.assertEqual(index["elideCommit"], "b"*40)
        self.assertEqual(index["configCommit"], "a"*40)
        rx, keyboard = index["targets"]
        self.assertEqual((rx["role"], rx["format"]), ("receiver", "uf2"))
        self.assertNotIn("boardId", rx)
        self.assertEqual(keyboard["asset"], "evo.uf2")
        self.assertEqual(keyboard["format"], "elim-v1")
        self.assertEqual((keyboard["boardId"], keyboard["layoutId"], keyboard["hwRev"]),
                         (0x45490001, 0x20002, 1))
        self.assertEqual((keyboard["appBase"], keyboard["imageBytes"]), (0x1000, 256))
        self.assertEqual(keyboard["imageSha256"], digest.hex())
        self.assertEqual(keyboard["sha256"], hashlib.sha256(block).hexdigest())


if __name__ == "__main__":
    unittest.main()
