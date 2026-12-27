"""Choose which recorded tests visitors see under "Watch a recorded test".

Run:  python pick_recording.py

Your choice is copied into featured/, which is part of the repository, so commit it to share
it. There is one place for each visitor and example, and a new choice replaces the old one.
Only tests of our two example pages can be chosen. To record a new one, test an example with
"Save this test" ticked. A good demo of the broken example ends with "could not finish" or
"problems found", and not at a limit. A good demo of the fixed example ends without problems.
"""
import json
import shutil
from datetime import datetime
from pathlib import Path

RECORDINGS = Path(__file__).parent / "recordings"
FEATURED = Path(__file__).parent / "featured"
EXAMPLES = ("broken", "fixed")
LABELS = {"screen-reader": "screen reader", "keyboard": "keyboard only", "low-vision": "low vision"}
LIMITS = {"steps": ", hit the step limit", "time": ", hit the time limit",
          "exploring": ", never tried anything", "gave-up": ", gave up too early"}
# Everything else, such as a delete key, stays behind.
KEPT = ("site", "persona", "limit", "title", "task", "real_site", "goal", "recorded_on", "steps", "report")


def read_test(folder):
    """A recording of one of our examples, or None if it is anything else."""
    try:
        test = json.loads((folder / "test.json").read_text(encoding="utf-8"))
        test.setdefault("persona", "screen-reader")  # recorded before tests had personas
        test.setdefault("limit", 40)
        ours = test["site"] in EXAMPLES and test["persona"] in LABELS and test["real_site"] is False
        return test if ours and test["steps"] and "done" in test["report"] else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def featured_folder(site, persona):
    return FEATURED / f"{site}-{persona}"


def is_good(test):
    """Does it show what its example is meant to show, without running into a limit or giving up early?"""
    return test["report"]["done"] == (test["site"] == "fixed") and test["report"]["ended"] not in LIMITS


def result_of(test):
    report = test["report"]
    if test["persona"] == "screen-reader":
        result = "finished" if report["done"] else "could not finish"
    else:
        result = "no problems" if report["done"] else "problems found"
    return f"{result}{LIMITS.get(report['ended'], '')} ({len(test['steps'])} steps)"


def load_recordings():
    """(folder, test, date) for each finished test of our examples, newest first."""
    found = []
    for folder in [*RECORDINGS.glob("[0-9]*-*"), *(RECORDINGS / "saved").glob("[!.]*")]:
        test = read_test(folder)
        if test:
            # Older recordings have the time in their name; saved tests have a random name.
            date = (datetime.fromtimestamp((folder / "test.json").stat().st_mtime) if folder.parent.name == "saved"
                    else datetime.strptime(folder.name[:15], "%Y%m%d-%H%M%S"))
            found.append((folder, test, date))
    return sorted(found, key=lambda entry: entry[2], reverse=True)


def feature(folder):
    """Copy a recording into featured/, replacing the one for the same visitor and example."""
    test = read_test(folder)
    if not test:
        raise ValueError("Only finished tests of our two example pages can be featured.")
    target = featured_folder(test["site"], test["persona"])
    new = target.with_name(target.name + ".new")
    # Copy first, so a failed copy leaves the old choice in place.
    if new.exists():
        shutil.rmtree(new)
    new.mkdir(parents=True)
    for number, step in enumerate(test["steps"], 1):
        if step.get("picture"):
            shutil.copyfile(folder / f"{number}.jpg", new / f"{number}.jpg")
    kept = {key: test[key] for key in KEPT if key in test}
    (new / "test.json").write_text(json.dumps(kept, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    if target.exists():
        shutil.rmtree(target)
    new.rename(target)
    return target


def main():
    print("Shown to visitors now:\n")
    for persona, label in LABELS.items():
        for site in EXAMPLES:
            test = read_test(featured_folder(site, persona))
            print(f"      {label:<13}  {site:<6}  {result_of(test) if test else 'NOTHING CHOSEN YET'}")
    found = load_recordings()
    if not found:
        print("\nThere are no recordings of our examples to choose from.")
        return
    print("\nRecordings you can choose, newest first (* makes a good demo):\n")
    for number, (_, test, date) in enumerate(found, 1):
        print(f"{number:>3}. {'*' if is_good(test) else ' '} {LABELS[test['persona']]:<13}  {test['site']:<6}  "
              f"{date:%d %b %Y, %H:%M}  {result_of(test)}")
    choice = input("\nType a number to choose one, or press Enter to leave: ").strip()
    if not choice:
        return
    if not choice.isdecimal() or not 1 <= int(choice) <= len(found):
        print("That number is not in the list. Nothing was changed.")
        return
    folder, test, date = found[int(choice) - 1]
    name = f"{LABELS[test['persona']]} test of the {test['site']} example"
    questions = []
    if not is_good(test):
        questions.append(f"This one ended with “{result_of(test)}”, so it isn’t a good demo. Use it anyway? (y/n): ")
    if featured_folder(test["site"], test["persona"]).exists():
        questions.append(f"Replace the current {name}? (y/n): ")
    for question in questions:
        if input(question).strip().lower() != "y":
            print("Nothing was changed.")
            return
    try:
        target = feature(folder)
    except OSError as error:
        print(f"It could not be copied ({error}). Nothing was changed.")
        return
    print(f"Done. Visitors will now see the {name} from {date:%d %b %Y, %H:%M}.\n"
          f"Commit {target.parent.name}/{target.name} to include it in the repository.")


if __name__ == "__main__":
    main()
