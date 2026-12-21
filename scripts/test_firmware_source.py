import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from firmware_source import CANDIDATE, LOCK, candidate_tree, pin, resolve, validate, verify_checkout


class SourceTest(unittest.TestCase):
    def test_workflow_output_format(self):
        data = json.loads(LOCK.read_text(encoding="utf8"))
        script = LOCK.parent / "scripts/firmware_source.py"
        ref = subprocess.check_output([sys.executable, "-B", script, "--ref"], text=True)
        self.assertEqual(ref, data["ref"] + "\n")
        sha = "1" * 40 if data["ref"] == CANDIDATE else data["ref"]
        outputs = subprocess.check_output([sys.executable, "-B", script, "--resolve", "pull_request"],
                                          text=True, input=json.dumps({"sha": sha, "tree": data["tree"]}))
        self.assertEqual(outputs.splitlines(), ["sha=" + sha, "publish=" + json.dumps(data["publish"])])

    def test_candidate_only_in_pull_request(self):
        self.assertEqual(CANDIDATE, "refactor/connection-management")
        reply = {"sha": "1" * 40, "tree": "2" * 40}
        lock = dict(ref=CANDIDATE, tree=reply["tree"], publish=False)
        self.assertEqual(resolve(lock, reply, "pull_request"), reply["sha"])
        for event in ("push", "workflow_dispatch"):
            with self.assertRaises(ValueError):
                resolve(lock, reply, event)
        with self.assertRaises(ValueError):
            resolve(lock, dict(reply, tree="3" * 40), "pull_request")
        for ref in ("main", "refactor/device-catalog", "a" * 39, "1" * 41):
            with self.assertRaises(ValueError):
                validate(dict(lock, ref=ref))
        with patch("firmware_source.subprocess.check_output", side_effect=["", "3" * 40, "1" * 40]):
            with self.assertRaises(ValueError):
                pin(".", lock)

    def test_local_tree_includes_new_files_and_preserves_index(self):
        with TemporaryDirectory() as directory:
            repo = Path(directory)

            def git(*args):
                return subprocess.check_output(["git", *args], cwd=repo, text=True).strip()

            git("init", "-q")
            (repo / "tracked").write_text("initial")
            git("add", "tracked")
            initial = git("write-tree")
            (repo / "tracked").write_text("modified")
            (repo / "new").write_text("new")
            snapshot = candidate_tree(repo)
            self.assertEqual(git("write-tree"), initial)
            self.assertNotEqual(snapshot, initial)
            git("add", "-A")
            self.assertEqual(snapshot, git("write-tree"))
            (repo / "tracked").unlink()
            self.assertNotEqual(snapshot, candidate_tree(repo))

    def test_verify_matrix_checkout(self):
        sha, tree = "1" * 40, "2" * 40
        lock = dict(ref=CANDIDATE, tree=tree, publish=False)
        for dirty, actual_tree, actual_sha in [("", tree, sha), (" M changed", tree, sha),
                                                ("", "3" * 40, sha), ("", tree, "4" * 40)]:
            with self.subTest(dirty=dirty, tree=actual_tree, sha=actual_sha), patch(
                    "firmware_source.subprocess.check_output", side_effect=[dirty, actual_tree, actual_sha]):
                if (dirty, actual_tree, actual_sha) == ("", tree, sha):
                    verify_checkout(".", lock, sha)
                else:
                    with self.assertRaises(ValueError):
                        verify_checkout(".", lock, sha)

    def test_pinning_allows_builds_without_publication(self):
        reply = {"sha": "1" * 40, "tree": "2" * 40}
        lock = dict(ref=CANDIDATE, tree=reply["tree"], publish=False)
        with self.assertRaises(ValueError):
            validate(dict(lock, publish=True))
        with patch("firmware_source.subprocess.check_output", side_effect=["", reply["tree"], reply["sha"]]):
            pinned = pin(".", lock)
        self.assertFalse(pinned["publish"])
        for event in ("pull_request", "push"):
            self.assertEqual(resolve(pinned, reply, event), reply["sha"])
        with self.assertRaises(ValueError):
            resolve(pinned, reply, "workflow_dispatch")

    def test_reviewed_candidate_is_bound_through_pin_and_matrix_checkout(self):
        sha, tree = "1" * 40, "2" * 40
        candidate = dict(ref=CANDIDATE, tree=tree, publish=False)
        reviewed = resolve(candidate, dict(sha=sha, tree=tree), "pull_request")
        with patch("firmware_source.clean_checkout", return_value=("3" * 40, sha)):
            with self.assertRaises(ValueError):
                pin(".", candidate)
        with patch("firmware_source.clean_checkout", return_value=(tree, reviewed)):
            pinned = pin(".", candidate)
            verify_checkout(".", pinned, reviewed)
        # Even identical files on a new branch head cannot replace the pinned commit.
        with patch("firmware_source.clean_checkout", return_value=(tree, "4" * 40)):
            with self.assertRaises(ValueError):
                verify_checkout(".", pinned, reviewed)
        self.assertFalse(pinned["publish"])

    def test_exact_commit_across_profiles(self):
        reply = {"sha": "1" * 40, "tree": "2" * 40}
        lock = dict(ref=reply["sha"], tree=reply["tree"], publish=True)
        for event in ("pull_request", "push", "workflow_dispatch"):
            self.assertEqual(resolve(lock, reply, event), reply["sha"])
            for key in reply:
                with self.assertRaises(ValueError):
                    resolve(lock, dict(reply, **{key: "3" * 40}), event)


if __name__ == "__main__":
    unittest.main()
