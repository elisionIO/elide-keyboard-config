"""Run with python3 scripts/test_release.py."""

import hashlib
import json
from targets import inspect, matrix, targets, validate_matrix, verify_artifact
from uf2_fixture import fixture
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from changelog import collect, entries
from release import release_notes, version_for


class ReleaseTest(unittest.TestCase):
    def test_verify_collected_artifact_before_upload(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "zephyr.uf2"
            for profile in ("dev", "release"):
                version = "" if profile == "dev" else "pre-12.2"
                for row, target in zip(matrix(profile), targets(), strict=True):
                    name = row["artifact-name"]
                    path.write_bytes(fixture(target, profile, version))
                    self.assertTrue(verify_artifact(path, name, profile, version)["sha256"])
                    for invalid_name, invalid_version in [(name + "-other", version), (name, "pre-1.1")]:
                        with self.assertRaises(ValueError):
                            verify_artifact(path, invalid_name, profile, invalid_version)
                    path.write_bytes(fixture(target, "dev" if profile == "release" else "release", version))
                    with self.assertRaises(ValueError):
                        verify_artifact(path, name, profile, version)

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

    @staticmethod
    def block(payload):
        return ("Internal title\n\n[elide:changelog:v1]\n" + payload
                + "\n[/elide:changelog]\n\nExtra metadata")

    @staticmethod
    def published(version, sha, notes=(), parents=()):
        preview = version.startswith("pre-")
        body = release_notes(version, sha, "e" * 40, {"include": []}, None,
                             [{"sha": sha, "subject": subject} for subject in notes], parents)
        return {"draft": False, "prerelease": preview, "tag_name": version if preview else "v" + version,
                "body": body}

    def test_only_one_isolated_block_is_published(self):
        marked = self.block('{"zh-CN":["第一条","另一条","第一条"]}')
        self.assertEqual(entries(marked.replace("\n", "\r\n")), ["第一条", "另一条"])
        for text in ["Log: title", "标题\n\n日志：未标记", "unmarked", marked + "\n\n" + marked,
                     marked.replace("[/elide:changelog]", ""), marked.replace(":v1]", ":v2]"),
                     marked.replace("[elide:", "> [elide:"), marked.replace("[/elide:", " [/elide:"),
                     marked.replace("]\n\nExtra", "]\nExtra"), marked.replace("\n\n[", "\n["),
                     marked.replace("第一条", "[elide:changelog:v1]")]:
            with self.subTest(text=text):
                self.assertEqual(entries(text), [])

    def test_reject_ambiguous_or_oversized_payloads(self):
        for payload in ['{}', 'null', '{"zh-CN":"text"}', '{"zh-CN":["a"],"en":["b"]}',
                        '{"zh-CN":["one"],"zh-CN":["two"]}', '{"zh-CN":[]}', '{"zh-CN":[1]}',
                        '{"zh-CN":["a",["nested"]]}', '{"zh-CN":["\\n"]}', '{"zh-CN":[""]}',
                        '{"zh-CN":["a",{}]}', '{"zh-CN":["\\ud800"]}', '{"zh-CN":[" a "]}',
                        '{"zh-CN":["a"]}\n{}', '{"zh-CN":["a"]}' + ' ' * 4096,
                        json.dumps({"zh-CN": ["x" * 161]}), json.dumps({"zh-CN": ["a"] * 9})]:
            with self.subTest(payload=payload[:32]):
                self.assertEqual(entries(self.block(payload)), [])

    def test_history_excludes_drafts_and_other_channels(self):
        base, head = "b" * 40, "c" * 40
        previous = self.published("pre-10.1", base, ["Earlier note"])

        def api(path):
            if "/releases?" in path:
                return [dict(previous, draft=True), self.published("0.5.0", "a" * 40), previous]
            self.assertTrue(path.endswith(base + "..." + head))
            return {"status": "ahead", "total_commits": 2, "commits": [
                {"sha": "d" * 40, "commit": {"message": "Never expose this title"}},
                {"sha": head, "commit": {"message": self.block('{"zh-CN":["第一条","第二条"]}')}}]}

        data = collect("x/y", head, "pre-11.1", api)
        self.assertEqual(data["changes"], [{"sha": head, "subject": t} for t in ["第一条", "第二条"]])
        self.assertEqual(data["history"], [{"version": "pre-10.1", "configCommit": base,
                                         "elideCommit": "e" * 40,
                                         "changes": [{"sha": base, "subject": "Earlier note"}]}])
        self.assertEqual(collect("x/y", base, "pre-10.2", api)["changes"], [])

    def test_history_requires_matching_release_and_both_commits(self):
        sha = "a" * 40
        old = self.published("0.5.0", sha)
        baseline = {"version": "0.5.0", "configCommit": sha, "elideCommit": "e" * 40, "changes": []}
        for link, expected in [(baseline, 2), (dict(baseline, elideCommit="d" * 40), 1),
                               (dict(baseline, configCommit="d" * 40), 1)]:
            newer = self.published("0.5.1", sha, parents=[link])
            data = collect("x/y", sha, "0.5.2", lambda _: [newer, old])
            self.assertEqual(len(data["history"]), expected)
        self.assertEqual(collect("x/y", sha, "0.4.0", lambda _: [old])["history"], [])

    def test_truncated_comparison_never_claims_a_complete_range(self):
        head = "c" * 40
        row = {"sha": head, "commit": {"message": self.block('{"zh-CN":["Published"]}')}}

        def api(path):
            if "/releases?" in path:
                return [self.published("pre-9.1", "b" * 40)]
            if "/compare/" in path:
                return {"status": "ahead", "total_commits": 2, "commits": [row]}
            return row

        self.assertEqual(collect("x/y", head, "pre-10.1", api),
                         {"changes": [{"sha": head, "subject": "Published"}], "history": []})

    def test_first_release_escapes_markdown_and_index(self):
        sha = "a" * 40
        def api(path):
            if "/releases?" in path:
                return []
            return {"sha": sha, "commit": {"message": self.block('{"zh-CN":["Fix <button> --> @owner"]}')}}
        data = collect("x/y", sha, "pre-1.1", api)
        text = release_notes("pre-1.1", sha, "b" * 40, {"include": []}, None, **data)
        self.assertIn("## 更新日志", text)
        self.assertIn("Fix &lt;button&gt;", text)
        self.assertEqual(text.count("-->"), 1)
        self.assertNotIn("Internal title", text)
        self.assertNotIn("Extra metadata", text)
        index = json.loads(text.split("<!-- elide-ota-v1\n")[1].split("\n-->")[0])
        self.assertEqual((index["changes"], index["history"]), (data["changes"], []))
        self.assertIn("本次发布未提供更新说明", self.published("pre-1.1", sha)["body"])

    def test_requires_approved_matrix_and_actual_binary(self):
        rows = matrix("release")
        for bad in (rows[:-1], rows+rows, matrix("dev"),
                    *([dict(rows[0], **change), *rows[1:]] for change in
                      ({"shield": "test108"}, {"board": "unknown"}, {"revision": 2}))):
            with self.assertRaises(ValueError):
                validate_matrix(bad, "release")
        for t in targets():
            for offset in (0, 8, 12, 16, 20, 24, 28, 33, 56, 175, 288, 320, 508):
                bad = fixture(t)
                bad[offset] ^= 1
                with self.subTest(offset=offset), self.assertRaises(ValueError):
                    inspect(bad, t, "release", "pre-12.2")
            for bad in (fixture(t, "dev"), fixture(t, version="0.3.0"),
                        fixture(dict(t, hardwareRevision=t["hardwareRevision"] % 65535 + 1)), fixture(dict(t, productId="test.fullsize108"))):
                with self.assertRaises(ValueError):
                    inspect(bad, t, "release", "pre-12.2")

    def test_index_separates_receiver_from_init_and_distinguishes_hashes(self):
        actual = targets()
        self.check_index(actual)
        extra = dict(actual[0], asset="Third.uf2", productId="example.extra")
        expanded = [extra, *reversed(actual)]
        with patch("targets.targets", return_value=expanded), patch("release.targets", return_value=expanded):
            self.check_index(expanded)

    def check_index(self, approved):
        by_id = {(row["productId"], row["hardwareRevision"]): row for row in approved}
        evo = by_id["elisionio.evo", 1]
        receiver = by_id["elisionio.receiver", 1]
        block = fixture(evo)
        digest = hashlib.sha256(block[32:288]).digest()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for target in approved:
                (root / target["asset"]).write_bytes(fixture(target))
            notes = release_notes("pre-12.2", "a"*40, "b"*40, {"include": matrix("release")}, root)
            (root / "test108.uf2").write_bytes(block)
            with self.assertRaises(ValueError):
                release_notes("pre-12.2", "a"*40, "b"*40, {"include": matrix("release")}, root)
        index = json.loads(notes.split("<!-- elide-ota-v1\n")[1].split("\n-->")[0])
        self.assertEqual(index["version"], "pre-12.2")
        self.assertEqual(index["elideCommit"], "b"*40)
        self.assertEqual(index["configCommit"], "a"*40)
        artifacts = {entry["asset"]: entry for entry in index["targets"]}
        self.assertCountEqual([entry["asset"] for entry in index["targets"]], [t["asset"] for t in approved])
        keyboard, rx = artifacts[evo["asset"]], artifacts[receiver["asset"]]
        self.assertEqual((rx["role"], rx["format"]), ("receiver", "uf2"))
        self.assertNotIn("boardId", rx)
        self.assertEqual(keyboard["asset"], evo["asset"])
        self.assertEqual(keyboard["format"], "elim-v1")
        self.assertEqual((keyboard["boardId"], keyboard["layoutId"], keyboard["hwRev"]),
                         (0x45490001, 0x20002, 1))
        self.assertEqual((keyboard["appBase"], keyboard["imageBytes"]), (0x1000, 256))
        self.assertEqual(keyboard["imageSha256"], digest.hex())
        self.assertEqual(keyboard["sha256"], hashlib.sha256(block).hexdigest())


if __name__ == "__main__":
    unittest.main()
