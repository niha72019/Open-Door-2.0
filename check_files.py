"""Runs the code-only checks on a set of HTML files, for the GitHub Action. No AI.

Run:  python check_files.py "demo-site/**/*.html"

In the action, the patterns come from OPEN_DOOR_FILES, one on each line. The report
goes to the job summary, or to the screen when run by hand. OPEN_DOOR_RESULT names a file for
the words of the pull request's comment. The exit code is 1 if there are problems, if a check could not finish, or if no files match.
"""
import asyncio
import glob
import html
import json
import os
import re
import sys
from pathlib import Path

from checks import find_problems, group_problems
from keyboard import check_keyboard
from low_vision import check_low_vision

LONGEST_CODE = 1500  # characters of code shown for each problem
LONGEST_SUMMARY = 900_000  # bytes; GitHub drops a summary over 1 MB


async def check_screen_reader(page, real_site=False):
    groups = group_problems(await find_problems(page, real_site))
    return {"groups": groups, "story": "Open Door checked that every button, link and text box has a name, "
                                       "and that nothing works only with a mouse."}


VISITORS = [
    ("Screen reader user", check_screen_reader),
    ("Keyboard-only visitor", check_keyboard),
    ("Visitor with low vision", check_low_vision),
]


def matching_files(patterns, folder="."):
    found = {Path(name).as_posix() for pattern in patterns.splitlines() if pattern.strip()
             for name in glob.glob(pattern.strip(), root_dir=folder, recursive=True)}
    return sorted(name for name in found
                  if (Path(folder) / name).is_file() and name.lower().endswith((".html", ".htm")))


async def check_file(page, real_site=False):
    """One (visitor, report, error) for each visitor. page is a file, or a page someone pasted."""
    results = []
    for visitor, check in VISITORS:
        try:
            results.append((visitor, await check(page, real_site), None))
        except Exception as error:  # the other checks can still tell people something
            results.append((visitor, {"groups": [], "story": ""},
                            f"{type(error).__name__}: {str(error).strip() or 'no details'}".splitlines()[0]))
    return results


def problems_in(results):
    return [(visitor, group, item) for visitor, report, _ in results
            for group in report["groups"] for item in group["items"]]


def count_of(number, word="problem"):
    return f"{number} {word}{'' if number == 1 else 's'}"


def plain(text):
    """Text from a page, shown exactly as it is rather than as Markdown or HTML."""
    return re.sub(r"([\\`*_{}\[\]()#|~!@:])", lambda m: f"&#{ord(m[1])};", html.escape(" ".join(text.split())))


def code_block(code):
    if len(code) > LONGEST_CODE:
        code = code[:LONGEST_CODE] + "\n… (shortened)"
    longest = max((len(run) for run in re.findall("`+", code)), default=0)
    fence = "`" * max(3, longest + 1)  # so code with backticks in it can't end the block early
    return f"{fence}\n{code}\n{fence}"


def summary_of(pages):
    """The whole report as Markdown."""
    total = sum(len(problems_in(results)) for results in pages.values())
    unfinished = sum(1 for results in pages.values() for _, _, error in results if error)
    lines = ["# 🚪 Open Door accessibility check", ""]
    if total:
        lines.append(f"**❌ {count_of(total)} found in {count_of(len(pages), 'page')}.**")
    elif not unfinished:
        lines.append(f"**✅ No problems found in {count_of(len(pages), 'page')}.**")
    if unfinished:
        lines.append(f"**⚠️ {count_of(unfinished, 'check')} could not finish, so this result is not complete.**")
    lines += ["", "| Page | " + " | ".join(visitor for visitor, _ in VISITORS) + " |",
              "| --- |" + " --- |" * len(VISITORS)]
    for name, results in pages.items():
        cells = []
        for _, report, error in results:
            number = sum(len(group["items"]) for group in report["groups"])
            partly = report.get("ended") == "steps"  # more items than the keyboard check has presses of Tab
            cells.append("⚠️ Not finished" if error else f"❌ {count_of(number)}" if number
                         else "⚠️ No problems, but only part was checked" if partly else "✅ No problems")
        lines.append(f"| {plain(name)} | " + " | ".join(cells) + " |")

    for name, results in pages.items():
        lines += ["", f"## {plain(name)}"]
        for visitor, report, error in results:
            lines += ["", f"### {visitor}", ""]
            if error:
                lines.append(f"⚠️ This check could not finish. {plain(error)}")
                continue
            lines.append(plain(report["story"]))
            for group in report["groups"]:
                lines += ["", f"#### ❌ {group['title']}", "", f"**Why it matters:** {group['why']}", "",
                          f"**How to fix it:** {plain(group['how'])}"]
                for number, item in enumerate(group["items"], 1):
                    lines += ["", f"**{number}.** {plain(item['problem'])}"]
                    if item.get("html"):
                        lines += ["", "Now:", "", code_block(item["html"])]
                    if item.get("fixed_html"):
                        lines += ["", "Suggested fix:", "", code_block(item["fixed_html"])]
    lines += ["", "---", "", "Checked by plain code, with no AI. This is a quick first check, not a full "
                             "accessibility audit. Hidden parts of each page are opened and checked too.", ""]
    text = "\n".join(lines)
    if len(text.encode()) > LONGEST_SUMMARY:
        text = text.encode()[:LONGEST_SUMMARY].decode(errors="ignore")
        # The cut can fall inside a code block, which a long fence of its own would not reliably close.
        text = text[:text.rfind("\n**")] + "\n\n**The rest was left out, because the report is too long for GitHub.**\n"
    return text


# What fix_files.py has rules for. The order can be fixed only if a tabindex caused it.
FIXABLE = {"button-name", "link-name", "box-label", "mouse-only", "unreachable", "focus-hidden", "contrast"}
PLACEHOLDER = re.compile(r"""=\s*["']TODO: describe this """)
LISTED = 50  # problems in the comment; the rest are in the summary


def comment_of(pages):
    """The pull request's comment, in plain words."""
    lines, total, by_hand, placeholders = [], 0, 0, 0
    for name, results in pages.items():
        found = problems_in(results)
        placeholders += len(PLACEHOLDER.findall(Path(name).read_text(encoding="utf-8", errors="replace")))
        if found or any(error for _, _, error in results):
            lines += ["", f"**{plain(name)}**", ""]
        for visitor, group, item in found:
            total += 1
            can_fix = group["kind"] in FIXABLE or group["kind"] == "order" and "tabindex" in item["problem"]
            by_hand += not can_fix
            if total <= LISTED:
                lines.append(f"- **{visitor}:** {plain(item['problem'])}{'' if can_fix else ' *(Needs a person.)*'}")
        lines += [f"- **{visitor}:** ⚠️ this check could not finish." for visitor, _, error in results if error]
    if total > LISTED:
        lines += ["", f"And {total - LISTED} more, listed in the check’s summary."]
    unfinished = any(error for results in pages.values() for _, _, error in results)
    heading = (f"❌ Open Door found {count_of(total)}" if total else "⚠️ Open Door could not finish every check" if unfinished
               else "✅ Open Door found no problems")
    if not total and not unfinished:
        lines = ["", f"It checked {count_of(len(pages), 'page')} for a screen reader user, a keyboard-only visitor "
                     "and a visitor with low vision."]
    if placeholders:
        lines += ["", f"✋ {count_of(placeholders, 'placeholder')} starting “TODO: describe this” still need"
                      f"{'s' if placeholders == 1 else ''} a person’s own words. The checks can’t tell them from real names."]
    if total and by_hand < total:
        rest = "" if not by_hand else " The ones marked “Needs a person” will stay."
        lines += ["", f"**Comment `/open-door fix` and I’ll fix them.**{rest}"]
    return "\n".join([f"### {heading}", *lines])


def annotate(message, name=None):
    """An error on the run's page and, for a file, on the pull request."""
    def safe(text, extra=""):
        for sign in "%\r\n" + extra:
            text = text.replace(sign, f"%{ord(sign):02X}")
        return text
    print(f"::error{f' file={safe(name, ":,")}' if name else ''}::{safe(message)}")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    on_github = os.environ.get("GITHUB_ACTIONS") == "true"
    patterns = "\n".join(sys.argv[1:]) or os.environ.get("OPEN_DOOR_FILES", "")
    names = matching_files(patterns)
    pages, failed = {}, not names
    if not names:
        message = f"No HTML files match {' '.join(patterns.split()) or 'an empty pattern'}, so nothing was checked."
        annotate(message) if on_github else print(message)
        summary = f"# 🚪 Open Door accessibility check\n\n**⚠️ {plain(message)}**\n"
    else:
        for name in names:
            print(f"Checking {name}")
            pages[name] = asyncio.run(check_file(name))
            for visitor, _, item in problems_in(pages[name]):
                failed = True
                message = f"{visitor}: {item['problem']}"
                annotate(message, name) if on_github else print("  -", message)
            for visitor, _, error in pages[name]:
                if error:
                    failed = True
                    message = f"{visitor}: this check could not finish. {error}"
                    annotate(message, name) if on_github else print("  !", message)
        summary = summary_of(pages)
    if os.environ.get("OPEN_DOOR_RESULT"):
        body = comment_of(pages) if pages else f"### ⚠️ Open Door had nothing to check\n\n{plain(message)}"
        Path(os.environ["OPEN_DOOR_RESULT"]).write_text(json.dumps({"body": body}), encoding="utf-8")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as file:
            file.write(summary)
    else:
        print("\n" + summary)
    print("Open Door: this check failed." if failed else "Open Door: no problems found.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
