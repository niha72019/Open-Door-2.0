"""Puts the fixes from fix_files.py on a new branch and opens a pull request. No AI.

The workflow runs this in a job of its own, which can write to the repository but never
opens the pages. It treats the report as data: only HTML files that match FILES are accepted.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

SAFE = re.compile(r"(?:[^/\\\x00-\x1f]+/)*[^/\\\x00-\x1f]+\.html?", re.IGNORECASE)
SETTING = ("GitHub didn’t let Open Door open the pull request itself. To allow it, go to Settings, Actions, General and "
           "tick “Allow GitHub Actions to create and approve pull requests”.")


def github(path, data=None):
    """Call GitHub with the workflow's own token."""
    command = ["gh", "api", f"repos/{os.environ['REPO']}/{path}"]
    if data is not None:
        command += ["--method", "POST", "--input", "-"]
    done = subprocess.run(command, input=json.dumps(data) if data is not None else None,
                          capture_output=True, text=True, encoding="utf-8")
    if done.returncode:
        raise RuntimeError(done.stderr.strip() or "GitHub refused the request")
    return json.loads(done.stdout)


def matches(name, patterns):
    """Does the file match a pattern such as demo-site/**/*.html?"""
    signs = {"**/": "(?:[^/]+/)*", "**": ".*", "*": "[^/]*", "?": "[^/]"}
    return any(re.fullmatch(re.sub(r"\*\*/|\*\*|\*|\?|[^*?]+", lambda m: signs.get(m[0]) or re.escape(m[0]), pattern.strip()),
                            name) for pattern in patterns.splitlines() if pattern.strip())


def read_report(path):
    report = json.loads(Path(path).read_text(encoding="utf-8"))
    files, body = report["files"], report["body"]
    for name, text in files.items():
        if not SAFE.fullmatch(name) or not matches(name, os.environ["FILES"]) or {".", ".."} & set(name.split("/")) or not isinstance(text, str):
            raise ValueError(f"The report has a file it should not: {name!r}")
    return files, str(body)[:65_000]


def publish(report_path):
    """Returns what to say on the original pull request."""
    number, sha = int(os.environ["PR"]), os.environ["SHA"]
    if not Path(report_path).is_file():
        return f"Open Door could not finish. [See what happened]({os.environ['RUN_URL']})."
    files, body = read_report(report_path)
    if not files:
        return "Open Door found nothing it could fix by itself.\n\n" + body

    target = github(f"pulls/{number}")["head"]["ref"]
    tree = github("git/trees", {
        "base_tree": github(f"git/commits/{sha}")["tree"]["sha"],
        "tree": [{"path": name, "mode": "100644", "type": "blob", "content": text} for name, text in files.items()]})
    commit = github("git/commits", {"message": f"Fix accessibility problems found in #{number}\n\nMade by Open Door "
                                               "with rules only, no AI.", "tree": tree["sha"], "parents": [sha]})
    branch = f"open-door/fix-{number}-{os.environ['RUN_ID']}"
    github("git/refs", {"ref": f"refs/heads/{branch}", "sha": commit["sha"]})
    try:
        opened = github("pulls", {"title": f"Open Door: accessibility fixes for #{number}",
                                  "head": branch, "base": target, "body": body})
    except RuntimeError as error:
        print(error)
        link = f"https://github.com/{os.environ['REPO']}/compare/{target}...{branch}?expand=1"
        reason = SETTING if "not permitted" in str(error) else "GitHub didn’t let Open Door open the pull request."
        return f"The fixes are ready on a new branch. {reason}\n\n[Open the pull request yourself](<{link}>).\n\n{body}"
    return f"Open Door’s fixes are ready to look at in #{opened['number']}. Merge it to add them to this pull request."


def main():
    failed = False
    try:
        words = publish(sys.argv[1])
    except Exception as error:
        print(f"{type(error).__name__}: {error}")
        words, failed = f"Open Door could not publish its fixes. [See what happened]({os.environ['RUN_URL']}).", True
    github(f"issues/{int(os.environ['PR'])}/comments", {"body": words[:65_000]})
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
