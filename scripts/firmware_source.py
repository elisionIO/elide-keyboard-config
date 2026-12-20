"""Resolve one reviewed firmware tree for the entire build matrix."""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

from products import ROOT, allocations, require

LOCK = ROOT / "elide.lock.json"
CANDIDATE = "refactor/device-catalog"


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


def pin(repo, lock):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=repo, text=True).strip()

    require(not git("status", "--porcelain"), "Commit the reviewed Elide changes first")
    tree = git("rev-parse", "HEAD^{tree}")
    if validate(lock) == CANDIDATE:
        require(tree == lock["tree"], "Candidate changed since review")
    return {"ref": git("rev-parse", "HEAD"), "tree": tree, "publish": lock["publish"]}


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
    action.add_argument("--base")
    args = parser.parse_args()
    data = json.loads(LOCK.read_text(encoding="utf8"))
    if args.base:
        compare_ledger(args.base)
    elif args.pin:
        LOCK.write_text(json.dumps(pin(args.pin, data), indent=2) + "\n", encoding="utf8", newline="\n")
    elif args.ref:
        print(validate(data))
    else:
        print("sha=" + resolve(data, json.load(sys.stdin), args.resolve))
        print("publish=" + json.dumps(data["publish"]))
