"""Turns a test into the words people see.

The web page, the video, the offline replay and the chat all use these words, so they
always agree.
"""
from endings import why_it_ended
from retell import ended_after, needs_retelling, retell
from unseen import REASONS

LABELS = {"screen-reader": "Screen reader", "keyboard": "Keyboard only", "low-vision": "Low vision"}
VERDICTS = {
    "keyboard": ("A keyboard-only visitor could use this page",
                 "A keyboard-only visitor would run into problems on this page"),
    "low-vision": ("A visitor with low vision could read this page",
                   "A visitor with low vision would struggle to read this page"),
}
NONE_FOUND = {
    "keyboard": "Everything clickable could be reached with Tab, each item showed where the keyboard was, "
                "nothing trapped the keyboard, and the order followed the page.",
    "low-vision": "All the text we could measure was dark enough, nothing made the page scroll sideways, "
                  "and no text was cut off or overlapping.",
}
SHOWN = 8  # places listed on one problem card, and problems listed for one place


def persona_of(test):
    return test.get("persona") if test.get("persona") in LABELS else "screen-reader"


def verdict(test):
    """The headline of the results."""
    persona, done = persona_of(test), bool(test["report"]["done"])
    if persona in VERDICTS:
        if done and test["report"].get("ended") == "steps":
            return "No problems for a keyboard-only visitor in the part we checked"
        return VERDICTS[persona][0 if done else 1]
    if test["report"].get("ended") == "gave-up" and not done:
        return "The AI gave up too early, so we can’t say whether a blind visitor could finish this task"
    if test["report"].get("ended") == "exploring" and not done:
        return "The AI never tried the task, so we can’t say whether a blind visitor could finish it"
    result = f"blind visitor {'could' if done else 'could not'} finish this task"
    return f"The AI reports that a {result}" if test.get("real_site") else f"A {result}"


def story_of(test):
    """What happened: the AI's own account, or for a recording without one, what its steps and the checks show."""
    return retell(test) if needs_retelling(test) else test["report"]["story"]


def ending_of(test):
    """Why the test ended. A small ending is only a note under the results, which already tell the story."""
    if needs_retelling(test):
        return {"kind": "recorded", "title": ended_after(test), "text": "", "next": "", "small": True}
    return why_it_ended(test)


def present_step(step, number):
    """One step as people read it: line is what happened, spoken is what Listen reads out."""
    shown = {"picture": step.get("picture", False), "box": step.get("box"), "problem": bool(step.get("problem")),
             "note": ""}
    if "heard" in step:
        shown["spoken"] = step["heard"]
        shown["line"] = f"{step['action']}, heard “{step['heard']}”"
    else:
        shown["line"] = step["text"]
    if step.get("unseen") in REASONS:
        shown["box"] = None
        shown["note"] = f"Nothing is outlined, because this item can’t be seen: {REASONS[step['unseen']]}."
    if step.get("alt"):
        shown["alt"] = step["alt"]
    elif shown["box"]:
        shown["alt"] = f"The page after step {number}. A pink outline marks the item described in this step."
    else:
        shown["alt"] = f"The page after step {number}. {shown['note']}".strip()
    return shown


def _which_ai(ai, steps):
    """Which model was used, and what the fallback did if it had to take over."""
    model, fallback, start = ai["model"], ai.get("fallback"), ai.get("from_step") or 1
    if not fallback:
        return f"AI model: {model}."
    if start == 1:
        return f"AI model: {fallback}. It did the whole test, because {model} wasn’t answering."
    when = f"From step {start}" if start <= steps else "After the last step"
    return f"AI models: {model}, then {fallback}. {when}, the second took over because the first stopped answering."


def _source(test):
    """How we know the result, and anything that may have changed it."""
    report = test["report"]
    if report.get("checked_by"):
        parts = [report["checked_by"]]
    elif test.get("site") == "paste":
        parts = ["On your own page we can’t confirm the result with code, so treat it as the AI’s opinion."]
    elif test.get("real_site"):
        parts = ["On a real website we can’t confirm the result with code, so treat it as the AI’s opinion."]
    else:
        parts = ["Confirmed by code: we checked whether the example page received the request."]
    if report.get("ai"):
        parts.append(_which_ai(report["ai"], len(test["steps"])))
    if report.get("note"):
        parts.append(report["note"])
    return " ".join(parts)


def _caption(test, steps):
    """The words under the picture beside the verdict."""
    report, number = test["report"], test["report"].get("key_step") or 0
    if not 1 <= number <= len(steps):
        return ""
    if persona_of(test) == "screen-reader":
        where = ("Where it finished" if report["done"] else
                 "Where it got stuck" if report.get("key_step_is_alert") else "Where it stopped")
        return f"{where}, step {number}: heard “{steps[number - 1]['spoken']}”"
    if report.get("key_label"):
        return report["key_label"]
    which = "The first problem" if report.get("key_step_is_alert") else "The last step"
    return f"{which}, step {number}: {steps[number - 1]['line']}"


def _group(group):
    """The same parts for every visitor: why it matters, how to fix it, and each place with its code."""
    how, places, more = group["how"], {}, 0
    if group.get("fix_code"):  # tests saved before every place had its own repair
        how = how.rstrip(":") + "."
    for item in group["items"]:
        code = item.get("html"), item.get("fixed_html") or group.get("fix_code")
        if not all(code):
            code = None, None
        # Places repaired by the same change share one Before and After.
        place = places.setdefault(code, {"html": code[0], "fixed_html": code[1], "problems": []})
        place["problems"].append(item["problem"])
    shown = list(places.values())[:SHOWN]
    for place in shown:
        more += len(place["problems"][SHOWN:])
        place["problems"] = place["problems"][:SHOWN]
    more += sum(len(place["problems"]) for place in list(places.values())[SHOWN:])
    return {"kind": group["kind"], "title": group["title"], "why": group["why"], "how": how, "places": shown, "more": more}


def present_report(test, steps):
    report, persona = test["report"], persona_of(test)
    first_page = test.get("real_site") and test.get("site") != "paste"
    where = "on the first page" if first_page else "on this page"
    groups = report.get("groups")
    if groups is None:
        title = "We couldn’t check this page’s code"
        note = "The page took too long to check, so there is no problem list this time."
    elif groups:
        title, note = "What to fix", f"Found {where} by code, not by the AI."
    else:
        title = "No problems found by the code check"
        note = NONE_FOUND.get(persona, f"We found no unnamed buttons, links or text boxes {where}, "
                                       "and nothing that needs a mouse.")
        if report.get("ended") == "steps" and persona == "keyboard":
            note = "We found no problems in the part of the page we checked."
        note += " Other kinds of problems are still possible."
    return {
        "done": bool(report["done"]),
        "verdict": verdict(test),
        "story": story_of(test),
        "source": _source(test),
        "key_step": report.get("key_step"),
        "caption": _caption(test, steps),
        "problems_title": title,
        "problems_note": note,
        "groups": [_group(group) for group in groups or []],
    }


def present(test):
    """Everything the page needs to show a test, running or finished."""
    steps = [present_step(step, number) for number, step in enumerate(test["steps"], 1)]
    persona = persona_of(test)
    shown = {
        "persona": persona, "who": LABELS[persona], "site": test.get("site"),
        # A recording is over, so only the steps it has matter.
        "limit": None if test.get("recorded_on") else test["limit"],
        "title": test["title"], "task": test["task"], "steps": steps,
        "report": present_report(test, steps) if test.get("report") else None,
        "ending": ending_of(test),
    }
    if test.get("recorded_on"):
        shown["recorded_on"] = test["recorded_on"]
    return shown
