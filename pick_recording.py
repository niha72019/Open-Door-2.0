"""Choose which recorded tests visitors see under "Watch a recorded test".

Nothing is shown until you choose it here. To record a new one, test one of our examples
with "Save this test" ticked. Your choice is a copy, so it stays when the saved test expires.

Run:  python3 pick_recording.py
"""
import json
import shutil
from datetime import datetime
from pathlib import Path

RECORDINGS = Path(__file__).parent / "recordings"
LIMITS = {"steps": ", hit the step limit", "time": ", hit the time limit"}
LABELS = {"screen-reader": "screen reader", "keyboard": "keyboard only", "low-vision": "low vision"}


def load_recordings():
    """Finished tests of our two examples, for every visitor, newest first."""
    found = []
    folders = [*RECORDINGS.glob("[0-9]*-*"), *(RECORDINGS / "saved").glob("[!.]*")]
    for folder in folders:
        try:
            test = json.loads((folder / "test.json").read_text(encoding="utf-8"))
            if test["site"] not in ("broken", "fixed"):
                continue
            # Older recordings have the time in their name; saved tests have a random name.
            date = (datetime.fromtimestamp((folder / "test.json").stat().st_mtime) if folder.parent.name == "saved"
                    else datetime.strptime(folder.name[:15], "%Y%m%d-%H%M%S"))
            report, persona = test["report"], test.get("persona", "screen-reader")
            if persona == "screen-reader":
                result = "finished" if report["done"] else "could not finish" + LIMITS.get(report["ended"], "")
            else:
                result = "no problems" if report["done"] else "problems found"
            found.append((date, (folder, test["site"], persona, f"{date:%d %b %Y, %H:%M}",
                                 f"{result} ({len(test['steps'])} steps)")))
        except (OSError, ValueError, KeyError, TypeError):
            print(f"Skipped {folder.name}: it is incomplete or cannot be read.")
    return [entry for _, entry in sorted(found, key=lambda item: item[0], reverse=True)]


def copy_to_example(folder, site, persona):
    target = RECORDINGS / f"example-{site}-{persona}"
    new = RECORDINGS / f"example-{site}-{persona}.new"
    # Copy first, so a failed copy leaves the old choice in place.
    if new.exists():
        shutil.rmtree(new)
    shutil.copytree(folder, new, ignore=shutil.ignore_patterns("owner.json", "video-*"))
    if target.exists():
        shutil.rmtree(target)
    new.rename(target)
    old = RECORDINGS / f"example-{site}"  # chosen before tests had personas
    if persona == "screen-reader" and old.exists():
        shutil.rmtree(old)


def main():
    found = load_recordings()
    if not found:
        print("No recordings of the broken or fixed example were found.")
        return
    print("Recordings of our examples, newest first:\n")
    for number, (_, site, persona, date, result) in enumerate(found, 1):
        print(f"{number:>3}.  {date}  {site:<6}  {LABELS.get(persona, persona):<13}  {result}")
    choice = input("\nType a number to choose one, or press Enter to leave: ").strip()
    if not choice:
        return
    if not choice.isdecimal() or not 1 <= int(choice) <= len(found):
        print("That number is not in the list. Nothing was changed.")
        return
    folder, site, persona, date, _ = found[int(choice) - 1]
    label = LABELS.get(persona, persona)
    chosen = [RECORDINGS / f"example-{site}-{persona}"]
    if persona == "screen-reader":
        chosen.append(RECORDINGS / f"example-{site}")
    if any(place.exists() for place in chosen):
        if input(f"Replace the current {label} recording of the {site} example? (y/n): ").strip().lower() != "y":
            print("Nothing was changed.")
            return
    try:
        copy_to_example(folder, site, persona)
    except PermissionError:
        print("You do not have permission to write there. Try again with sudo in front of the command.")
        return
    print(f"Done. Visitors will now see the {label} test of the {site} example from {date}.")


if __name__ == "__main__":
    main()
