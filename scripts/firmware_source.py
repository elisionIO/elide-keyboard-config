"""Resolve one reviewed firmware tree for the entire build matrix."""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory

from products import ROOT, allocations, require

LOCK = ROOT / "elide.lock.json"
CANDIDATE = "refactor/connection-management"


def full_id(value):
    return isinstance(value, str) and re.fullmatch("[a-f0-9]{40}", value) is not None


def validate(lock):
    require(set(lock) == {"ref", "tree", "publish"} and type(lock["publish"]) is bool and
            full_id(lock["tree"]) and
            (lock["ref"] == CANDIDATE or full_id(lock["ref"])), "Expected reviewed firmware source")
    require(not lock["publish"] or full_id(lock["ref"]), "Cannot publish a candidate branch")
    return lock["ref"]


def resolve(lock, actual, event):
    ref = validate(lock)
    require(full_id(actual["sha"]) and actual["tree"] == lock["tree"], "Elide tree changed")
    if ref == CANDIDATE:
        require(event == "pull_request", "Pin the reviewed Elide commit before merging or publishing")
    else:
        require(ref == actual["sha"], "Elide commit changed")
    require(event != "workflow_dispatch" or lock["publish"], "Release disabled by the reviewed lock")
    return actual["sha"]


def _git(repo, *args, env=None):
    return subprocess.check_output(["git", *args], cwd=repo, env=env, text=True).strip()


def candidate_tree(repo):
    """Preview the tree including untracked files without staging or committing anything."""
    git = partial(_git, repo)
    require(not git("rev-parse", "--show-prefix"), "Specify the Elide repository root")
    index = Path(git("rev-parse", "--path-format=absolute", "--git-path", "index"))
    objects = git("rev-parse", "--path-format=absolute", "--git-path", "objects")
    with TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        (scratch / "objects").mkdir()
        if index.exists():
            shutil.copyfile(index, scratch / "index")
        env = dict(os.environ, GIT_INDEX_FILE=str(scratch / "index"),
                   GIT_OBJECT_DIRECTORY=str(scratch / "objects"),
                   GIT_ALTERNATE_OBJECT_DIRECTORIES=objects)
        git("add", "-A", env=env)
        return git("write-tree", env=env)


def clean_checkout(repo):
    require(not _git(repo, "status", "--porcelain"), "Commit the reviewed Elide changes first")
    return _git(repo, "rev-parse", "HEAD^{tree}"), _git(repo, "rev-parse", "HEAD")


def verify_checkout(repo, lock, expected_sha):
    ref = validate(lock)
    tree, sha = clean_checkout(repo)
    require(tree == lock["tree"], "Elide checkout tree changed")
    require(full_id(sha) and sha == expected_sha and ref in (CANDIDATE, sha),
            "Elide checkout differs from the matrix revision")


def pin(repo, lock):
    tree, sha = clean_checkout(repo)
    if validate(lock) == CANDIDATE:
        require(tree == lock["tree"], "Candidate changed since review")
    return {"ref": sha, "tree": tree, "publish": lock["publish"]}


def compare_ledger(base):
    require(full_id(base), "Expected the base revision")
    path = "product-ids.json"
    listing = subprocess.check_output(["git", "ls-tree", base, "--", path], cwd=ROOT)
    previous = json.loads(subprocess.check_output(["git", "show", base + ":" + path], cwd=ROOT)) if listing else []
    allocations(json.loads((ROOT / path).read_text(encoding="utf8")), previous)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--ref", action="store_true")
    action.add_argument("--resolve", choices=["pull_request", "push", "workflow_dispatch"])
    action.add_argument("--pin", type=Path)
    action.add_argument("--candidate-tree", type=Path)
    action.add_argument("--verify-checkout", nargs=2, metavar=("REPO", "SHA"))
    action.add_argument("--base")
    args = parser.parse_args()
    data = json.loads(LOCK.read_text(encoding="utf8"))
    if args.base:
        compare_ledger(args.base)
    elif args.candidate_tree:
        print(candidate_tree(args.candidate_tree))
    elif args.verify_checkout:
        verify_checkout(args.verify_checkout[0], data, args.verify_checkout[1])
    elif args.pin:
        LOCK.write_text(json.dumps(pin(args.pin, data), indent=2) + "\n", encoding="utf8", newline="\n")
    elif args.ref:
        print(validate(data))
    else:
        print("sha=" + resolve(data, json.load(sys.stdin), args.resolve))
        print("publish=" + json.dumps(data["publish"]))
