"""Tells how a recording ended, using only its recorded steps and the code checks. No AI.

Used for screen reader recordings where the AI never gave its own account, for example because
it went silent or hit a limit. A part that the steps or checks don't show is left out.
"""
import re

MOVES = ("pressed Tab", "pressed Shift+Tab")
TRIES = ("pressed Enter", "pressed Space")
TOP = "Top of page."
TIMES = {1: "once", 2: "twice", 3: "three times", 4: "four times", 5: "five times"}


def needs_retelling(test):
    """Is this a recording of a task that wasn't finished, without the AI's own account of it?"""
    report = test.get("report")
    if not report or not test.get("recorded_on") or report["done"] or not test["steps"]:
        return False
    if (test.get("persona") or "screen-reader") != "screen-reader":
        return False
    # "stuck" is the AI's own word, unless our code ended the test.
    return report.get("ended") in ("silent", "steps", "time", "exploring", "gave-up") or bool(report.get("stuck_on"))


def ended_after(test):
    count = len(test["steps"])
    return f"Recording ended after {count} step{'' if count == 1 else 's'}"


def message_in(step):
    return step["heard"].partition(". Message: ")[2]


def item_in(step):
    """What the keyboard was on, without what a text box contains."""
    return step["heard"].partition(". Message: ")[0].partition(", contains '")[0]


def did(step):
    """The action of a step, in words."""
    if step["action"] not in TRIES:
        return step["action"]
    role, _, name = item_in(step).partition(", ")
    if name == "NO NAME":
        return f"pressed a {role} with no name"
    return "pressed Send" if name.startswith("Send ") else f"pressed “{name}”"


def whole_trips(steps):
    """Complete trips: from the top of the page back to the top, moving one way all the time."""
    trips, way, on_trip, before = 0, None, False, None
    for step in steps:
        item, action = item_in(step), step["action"]
        if action in MOVES:
            if action != way:
                way, on_trip = action, False
            if item.startswith(TOP) and before != item:
                trips += on_trip
                on_trip = True
        elif item != before:
            on_trip = False  # the keyboard was moved, or the page changed
        before = item
    return trips


def words_of(text):
    return re.findall(r"\w+", text.lower())


def out_of_reach(message, groups):
    """(the choices the message asks for, what can't be picked) if the checks found that they need a mouse."""
    for group in groups or []:
        if group["kind"] != "mouse-only":
            continue
        for item in group["items"]:
            found = re.match(r'"(.+?)" \(under "(.+?)"\)', item["problem"])
            if not found or " ".join(words_of(found[2])) not in " ".join(words_of(message)):
                continue
            label = found[2]
            same = [re.match(r'"(.+?)" \(under "(.+?)"\)', other["problem"]) for other in group["items"]]
            numbers = all(other[1].isdigit() for other in same if other and other[2] == label)
            thing = re.fullmatch(r"How many (\w+?)s?\?", label)
            choices = f"the {thing[1]} choices" if thing else f"the choices under “{label}”"
            return choices, "a number" if numbers else "one"
    return None


def retell(test):
    steps, report = test["steps"], test["report"]
    alerts = [n for n, step in enumerate(steps) if step.get("alert") and message_in(step)]
    messages = [n for n, step in enumerate(steps) if message_in(step)]
    if not messages:
        tried = [step for step in steps if step["action"] in TRIES or step["action"].startswith("typed ")]
        told = [f"The last thing the AI heard was “{steps[-1]['heard']}”." if tried else
                "The AI moved through the page, but never pressed Enter on an item or typed anything."]
        return " ".join(told + searched(whole_trips(steps)))
    key = (alerts or messages)[-1]
    message = message_in(steps[key])
    opened = [re.fullmatch(r"(.+ form) opened\.?", message_in(step)) for step in steps[:key] if step["action"] in TRIES]
    actions = [f"opened the {found[1].lower()}" for found in opened if found][:1] + [did(steps[key])]
    told = [f"The AI {' and '.join(actions)}, then heard “{message}”"]
    missing, trips = out_of_reach(message, report.get("groups")), whole_trips(steps[key + 1:])
    if missing:
        choices, pick = missing
        start = f"It searched the whole page {times(trips)}, but {choices}" if trips else choices[0].upper() + choices[1:]
        told.append(f"{start} can’t be reached with a keyboard, so there was no way to pick {pick}.")
    else:
        told += searched(trips)
    return " ".join(told)


def times(count):
    return TIMES.get(count, f"{count} times")


def searched(trips):
    return [f"It went through the whole page {times(trips)}."] if trips else []
