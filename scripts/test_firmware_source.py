import json
import subprocess
import sys
import unittest
from unittest.mock import patch

from firmware_source import CANDIDATE, LOCK, pin, resolve, validate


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
        reply = {"sha": "1" * 40, "tree": "2" * 40}
        lock = dict(ref=CANDIDATE, tree=reply["tree"], publish=False)
        self.assertEqual(resolve(lock, reply, "pull_request"), reply["sha"])
        for event in ("push", "workflow_dispatch"):
            with self.assertRaises(ValueError):
                resolve(lock, reply, event)
        with self.assertRaises(ValueError):
            resolve(lock, dict(reply, tree="3" * 40), "pull_request")
        with self.assertRaises(ValueError):
            validate(dict(lock, ref="main"))
        with patch("firmware_source.subprocess.check_output", side_effect=["", "3" * 40]):
            with self.assertRaises(ValueError):
                pin(".", lock)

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
