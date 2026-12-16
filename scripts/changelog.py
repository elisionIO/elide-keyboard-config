"""Read public commit subjects for release notes without exposing private Elide messages."""
import json
import os
import re
import subprocess


def github(path):
    return json.loads(subprocess.check_output(["gh", "api", path], encoding="utf-8"))


def previous(repo, preview, api):
    page = 1
    while True:
        releases = api(f"repos/{repo}/releases?per_page=100&page={page}")
        for item in releases:
            if item["draft"] or item["prerelease"] != preview:
                continue
            found = re.search(r"<!-- elide-ota-v1\r?\n(.+?)\r?\n-->", item.get("body") or "")
            if found:
                try:
                    index = json.loads(found[1])
                except ValueError:
                    continue
                if isinstance(index, dict) and index.get("schema") == 1:
                    sha = index.get("configCommit")
                    if isinstance(sha, str) and re.fullmatch("[a-f0-9]{40}", sha):
                        return sha
        if len(releases) < 100:
            return None
        page += 1


def subjects(repo, head, preview, api=github):
    base = previous(repo, preview, api)
    if base == head:
        return []
    if base:
        comparison = api(f"repos/{repo}/compare/{base}...{head}")
        commits = comparison["commits"] if comparison["status"] == "ahead" else []
    else:
        commits = []
    if not commits:
        commits = [api(f"repos/{repo}/commits/{head}")]
    changes = []
    for row in reversed(commits[-50:]):
        subject = " ".join(row["commit"]["message"].partition("\n")[0].split())[:160]
        if subject:
            changes.append({"sha": row["sha"], "subject": subject})
    return changes


if __name__ == "__main__":
    print(json.dumps(subjects(os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_SHA"],
                              os.environ["GITHUB_EVENT_NAME"] == "push")))
