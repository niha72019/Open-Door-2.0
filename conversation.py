"""Keeps one Open Door comment on a pull request up to date, and commits the fixes. No AI.

Run by the workflow:  python3 conversation.py status RESULT_FILE   (the check has finished)
                      python3 conversation.py start                (someone asked for the fixes)
                      python3 conversation.py finish FIXES_FILE    (the fixes are ready)

These jobs can write to the repository, but never open the pages. What the other jobs found
is treated as data: only HTML files that match FILES can be committed.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote

MARKER = "<!-- open-door-status -->"  # how we find our own comment again
BOT = "github-actions[bot]"
CHECK = "Accessibility check"  # the name of the job that checks the pages
TITLE = "Open Door: accessibility fixes"
# GitHub would hold the runs for this commit until someone approves them, so they are skipped
# and we report the result ourselves. GitHub needs the two empty lines.
MESSAGE = f"{TITLE}\n\nMade with rules only, no AI, because someone commented /open-door fix.\n\n\nskip-checks: true"
SAFE = re.compile(r"(?:[^/\\\x00-\x1f]+/)*[^/\\\x00-\x1f]+\.html?", re.IGNORECASE)
LONGEST = 65_000  # GitHub allows 65,536 characters


def github(path, data=None, method=None):
    """Call GitHub with the workflow's own token."""
    command = ["gh", "api", f"repos/{os.environ['REPO']}/{path}".rstrip("/")]
    if data is not None:
        command += ["--method", method or "POST", "--input", "-"]
    done = subprocess.run(command, input=json.dumps(data) if data is not None else None,
                          capture_output=True, text=True, encoding="utf-8")
    if done.returncode:
        raise RuntimeError(f"{done.stderr.strip()} {done.stdout.strip()}".strip() or "GitHub refused the request")
    return json.loads(done.stdout)


def say(words):
    """Write our one comment: change it if it is there, or else add it."""
    number, page = int(os.environ["PR"]), 1
    body = {"body": f"{MARKER}\n{words}"[:LONGEST]}
    while True:
        comments = github(f"issues/{number}/comments?per_page=100&page={page}")
        for comment in comments:
            # Anyone can type the marker, so the comment also has to be the bot's.
            if comment["user"]["login"] == BOT and comment["body"].startswith(MARKER):
                return github(f"issues/comments/{comment['id']}", body, "PATCH")
        if len(comments) < 100:
            return github(f"issues/{number}/comments", body)
        page += 1


def run_link(words="See what happened"):
    return f"[{words}]({os.environ['RUN_URL']})"


def read(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# ---- After a check ----

def status(path):
    pull = github(f"pulls/{int(os.environ['PR'])}")
    if pull["head"]["sha"] != os.environ["SHA"]:
        return print("The pull request has changed since, so a newer run will write the comment.")
    result = read(path)
    say(str(result["body"]) if result else f"### ⚠️ Open Door could not finish checking\n\n{run_link()}.")


# ---- After /open-door fix ----

def refusal(pull):
    """Why this pull request can't be fixed, or None."""
    if (pull["head"]["repo"] or {}).get("full_name") != os.environ["REPO"]:
        return "Open Door only fixes pull requests whose branch is in this repository, not in a fork."
    if pull["state"] != "open":
        return "Open Door only fixes open pull requests."
    if pull["head"]["ref"] == pull["head"]["repo"]["default_branch"]:
        return "Open Door doesn’t commit to the repository’s main branch. Move the change to another branch first."
    return None


def start():
    pull = github(f"pulls/{int(os.environ['PR'])}")
    reason = refusal(pull)
    say(f"### 🚪 Open Door can’t fix this one\n\n{reason}" if reason else
        f"### ⏳ Working on it… (about a minute)\n\nOpen Door is fixing the pages and checking them again. "
        f"The result will appear here. {run_link('Watch it work')}.")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as file:
        file.write(f"go={'no' if reason else 'yes'}\nsha={pull['head']['sha']}\n")


def matches(name, patterns):
    """Does the file match a pattern such as demo-site/**/*.html?"""
    signs = {"**/": "(?:[^/]+/)*", "**": ".*", "*": "[^/]*", "?": "[^/]"}
    return any(re.fullmatch(re.sub(r"\*\*/|\*\*|\*|\?|[^*?]+", lambda m: signs.get(m[0]) or re.escape(m[0]), pattern.strip()),
                            name) for pattern in patterns.splitlines() if pattern.strip())


def check_names(sha):
    """The check may be called “Open Door / Accessibility check”, so use the name it had before."""
    runs = github(f"commits/{sha}/check-runs?per_page=100")["check_runs"]
    names = {run["name"] for run in runs if run["app"]["slug"] == "github-actions" and run["name"].endswith(CHECK)}
    return sorted(names) or [CHECK]


def finish(path):
    report = read(path)
    if not report:
        return say(f"### ⚠️ Open Door could not finish the fixes\n\nNothing was changed. {run_link()}.")
    files, body, sha = report["files"], str(report["body"]), os.environ["SHA"]
    for name, text in files.items():
        if not SAFE.fullmatch(name) or {".", ".."} & set(name.split("/")) or not isinstance(text, str) \
                or not matches(name, os.environ["FILES"]):
            raise ValueError(f"The report has a file it should not: {name!r}")
    if not files:
        return say(f"### 🚪 Open Door found nothing it could fix by itself\n\n{body}")

    pull = github(f"pulls/{int(os.environ['PR'])}")
    if reason := refusal(pull):
        return say(f"### 🚪 Open Door can’t fix this one\n\n{reason}")
    if pull["head"]["sha"] != sha:
        if github(f"git/commits/{pull['head']['sha']}")["message"].startswith(TITLE):
            return print("Another run has just made the fixes, and its comment is there already.")
        return say("### 🚪 The branch changed while Open Door was working\n\nNothing was committed. "
                   "Comment `/open-door fix` again to fix the newest version.")
    tree = github("git/trees", {
        "base_tree": github(f"git/commits/{sha}")["tree"]["sha"],
        "tree": [{"path": name, "mode": "100644", "type": "blob", "content": text} for name, text in files.items()]})
    commit = github("git/commits", {"message": MESSAGE, "tree": tree["sha"], "parents": [sha]})["sha"]
    # Without force, GitHub refuses if anyone has pushed in the meantime.
    github(f"git/refs/heads/{quote(pull['head']['ref'])}", {"sha": commit, "force": False}, "PATCH")

    was, now, clean = int(report["was"]), int(report["now"]), report["clean"] is True
    problems = f"{now} problem{'' if now == 1 else 's'}"
    try:
        for name in check_names(sha):
            github("check-runs", {
                "name": name, "head_sha": commit, "status": "completed", "conclusion": "success" if clean else "failure",
                "details_url": os.environ["RUN_URL"],
                "output": {"title": f"{problems} after Open Door’s fixes", "summary": body[:LONGEST]}})
        checked = ""
    except RuntimeError as error:
        print(error)
        checked = " GitHub didn’t let Open Door add the check result to the pull request, so it is only here."
    link = f"https://github.com/{os.environ['REPO']}/commit/{commit}"
    heading = "✅ Open Door fixed this, with no problems left" if clean else "❌ Open Door fixed what it could"
    say(f"### {heading}\n\nThe checks found **{was} before** and **{now} after**. "
        f"Every fix is in one commit: [{commit[:7]}]({link}).{checked}\n\n{body}\n\n"
        f"**Changed your mind?** Undo the commit with these lines, on this branch:\n\n"
        f"```\ngit pull\ngit revert {commit[:7]}\ngit push\n```")


def main():
    step, *rest = sys.argv[1:]
    try:
        {"status": status, "start": start, "finish": finish}[step](*rest)
    except Exception as error:
        print(f"{type(error).__name__}: {error}")
        try:
            say(f"### ⚠️ Open Door could not finish\n\n{run_link()}.")
        except RuntimeError as also:
            print(also)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
