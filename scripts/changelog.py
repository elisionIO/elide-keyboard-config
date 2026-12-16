"""Collect explicitly published Config notes. Never query private commit messages."""
import json
import os
import re
import subprocess


START = "[elide:changelog:v1]"
END = "[/elide:changelog]"
SHA = re.compile("[a-f0-9]{40}")
VERSION = re.compile(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}")
PREVIEW = re.compile(r"pre-([1-9][0-9]*)\.([1-9][0-9]*)")


def github(path):
    return json.loads(subprocess.check_output(["gh", "api", path], encoding="utf-8"))


def unique_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return result


def valid_text(text):
    return (isinstance(text, str) and 1 <= len(text) <= 160 and text.strip() == text
            and text.isprintable())


def entries(message):
    """The only publishable text is one isolated, three-line block in the body."""
    lines = message.replace("\r\n", "\n").split("\n")
    if START not in lines or message.lower().count("elide:changelog") != 2:
        return []
    i = lines.index(START)
    if (i < 2 or lines[i - 1] or i + 2 >= len(lines) or lines[i + 2] != END
            or (i + 3 < len(lines) and lines[i + 3]) or len(lines[i + 1]) > 4096):
        return []
    try:
        data = json.loads(lines[i + 1], object_pairs_hook=unique_keys)
    except (ValueError, RecursionError):
        return []
    if not isinstance(data, dict) or data.keys() != {"zh-CN"}:
        return []
    items = data["zh-CN"]
    if not isinstance(items, list) or not 1 <= len(items) <= 8 or not all(map(valid_text, items)):
        return []
    return list(dict.fromkeys(items))


def prior_releases(repo, preview, api):
    page = 1
    while True:
        rows = api(f"repos/{repo}/releases?per_page=100&page={page}")
        for row in rows:
            if row["draft"] or row["prerelease"] != preview:
                continue
            matches = re.findall(r"<!-- elide-ota-v1\r?\n([^\r\n]+)\r?\n-->", row.get("body") or "")
            if len(matches) != 1:
                return
            try:
                index = json.loads(matches[0], object_pairs_hook=unique_keys)
            except (ValueError, RecursionError):
                return
            if not isinstance(index, dict) or index.get("schema") != 1:
                return
            version = index.get("version")
            if (not isinstance(version, str) or len(version) > 15
                    or not (PREVIEW if preview else VERSION).fullmatch(version)
                    or row.get("tag_name") != (version if preview else "v" + version)
                    or not all(isinstance(index.get(k), str) and SHA.fullmatch(index[k])
                               for k in ("configCommit", "elideCommit"))):
                return
            changes = index.get("changes")
            if not isinstance(changes, list) or len(changes) > 50:
                return
            for change in changes:
                if (not isinstance(change, dict) or change.keys() != {"sha", "subject"}
                        or not isinstance(change["sha"], str) or not SHA.fullmatch(change["sha"])
                        or not valid_text(change["subject"])):
                    return
            yield index
        if len(rows) < 100:
            return
        page += 1


def version_key(version):
    return tuple(map(int, version.removeprefix("pre-").split(".")))


def history(version, prior, older):
    """Stop at the first missing, out-of-order or edited link in this channel."""
    records = []
    size = 0
    while prior and len(records) < 12 and version_key(prior["version"]) < version_key(version):
        entry = {k: prior[k] for k in ("version", "configCommit", "elideCommit", "changes")}
        size += len(json.dumps(entry, ensure_ascii=False).encode("utf-8"))
        if size > 24 * 1024:
            break
        records.append(entry)
        links = prior.get("history")
        if not isinstance(links, list) or not links:
            break
        version = prior["version"]
        prior = next(older, None)
        if not prior or links[0] != {k: prior[k] for k in entry}:
            break
    return records


def collect(repo, head, version, api=github):
    older = prior_releases(repo, version.startswith("pre-"), api)
    prior = next(older, None)
    commits = []
    if prior and prior["configCommit"] != head:
        base = prior["configCommit"]
        comparison = api(f"repos/{repo}/compare/{base}...{head}")
        commits = comparison["commits"]
        if (comparison["status"] != "ahead" or not commits or commits[-1]["sha"] != head
                or len(commits) != comparison["total_commits"]):
            prior = None
    if not prior:
        commits = [api(f"repos/{repo}/commits/{head}")]
    changes = [{"sha": row["sha"], "subject": text}
               for row in reversed(commits) for text in entries(row["commit"]["message"])]
    # Truncated lists must not be presented as a complete interval.
    return {"changes": changes[:50],
            "history": history(version, prior, older) if len(changes) <= 50 else []}


if __name__ == "__main__":
    print(json.dumps(collect(os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_SHA"],
                             os.environ["VERSION"])))
