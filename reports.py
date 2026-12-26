"""Turns a test into the words people see, in English or Hindi.

The web page, the video, the offline replay and the chat all use these words, so they
always agree. Tests are kept in English and translated when they are shown.
"""
from words import t, translate, translate_action, translate_date, translate_heard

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
LIMITS = {"steps": "It stopped at our step limit, so more time might have helped.",
          "time": "It stopped at our 3-minute limit, so more time might have helped."}


def persona_of(test):
    return test.get("persona") if test.get("persona") in LABELS else "screen-reader"


def verdict(test):
    """The headline of the results, in English."""
    persona, done = persona_of(test), bool(test["report"]["done"])
    if persona in VERDICTS:
        return VERDICTS[persona][0 if done else 1]
    result = f"blind visitor {'could' if done else 'could not'} finish this task"
    return f"The AI reports that a {result}" if test.get("real_site") else f"A {result}"


def present_step(step, number, lang="en"):
    """One step as people read it: line is what happened, spoken is what Listen reads out."""
    shown = {"picture": step.get("picture", False), "box": step.get("box"), "problem": bool(step.get("problem"))}
    if "heard" in step:
        shown["spoken"] = translate_heard(step["heard"], lang)
        shown["spoken_en"] = step["heard"]  # for computers without a Hindi voice
        shown["line"] = t("{action}, heard “{heard}”", lang,
                          action=translate_action(step["action"], lang), heard=shown["spoken"])
    else:
        shown["line"] = translate(step["text"], lang)
    if step.get("alt"):
        shown["alt"] = translate(step["alt"], lang)
    elif step.get("box"):
        shown["alt"] = t("The page after step {n}. A pink outline marks the item described in this step.",
                         lang, n=number)
    else:
        shown["alt"] = t("The page after step {n}", lang, n=number)
    return shown


def _story(test, steps, lang):
    """In Hindi, the AI's own English summary gives way to one made from the steps."""
    if persona_of(test) != "screen-reader" or lang == "en":
        return translate(test["report"]["story"], lang)
    last = next((step for step in reversed(test["steps"]) if ". Message: " in step["heard"]), None)
    heard = last["heard"].partition(". Message: ")[2] if last else None
    if heard:
        heard = translate(heard, lang)
    elif steps:
        heard = steps[-1]["spoken"]
    return t("The AI took {n} steps. The last thing it heard was “{heard}”.", lang, n=len(steps), heard=heard or "")


def _source(test, lang):
    """How we know the result, and anything that may have changed it."""
    report = test["report"]
    parts = []
    if report.get("checked_by"):
        parts.append(report["checked_by"])
    else:
        if not report["done"] and report.get("ended") in LIMITS:
            parts.append(LIMITS[report["ended"]])
        if test.get("site") == "paste":
            parts.append("On your own page we can’t confirm the result with code, so treat it as the AI’s opinion.")
        elif test.get("real_site"):
            parts.append("On a real website we can’t confirm the result with code, so treat it as the AI’s opinion.")
        else:
            parts.append("Confirmed by code: we checked whether the example page received the request.")
    if report.get("note"):
        parts.append(report["note"])
    return " ".join(translate(part, lang) for part in parts)


def _caption(test, steps, lang):
    """The words under the picture beside the verdict."""
    report, number = test["report"], test["report"].get("key_step") or 0
    if not 1 <= number <= len(steps):
        return ""
    if persona_of(test) == "screen-reader":
        where = ("Where it finished" if report["done"] else
                 "Where it got stuck" if report.get("key_step_is_alert") else "Where it stopped")
        return t(where + ", step {n}: heard “{heard}”", lang, n=number, heard=steps[number - 1]["spoken"])
    if report.get("key_label"):
        return translate(report["key_label"], lang)
    which = "The first problem" if report.get("key_step_is_alert") else "The last step"
    return t(which + ", step {n}: {line}", lang, n=number, line=steps[number - 1]["line"])


def _groups(groups, lang):
    return [{**group, "title": translate(group["title"], lang), "why": translate(group["why"], lang),
             "how": translate(group["how"], lang),
             "items": [{"problem": translate(item["problem"], lang), "html": item.get("html"),
                        "fixed_html": item.get("fixed_html")} for item in group["items"]]}
            for group in groups]


def present_report(test, steps, lang="en"):
    report, persona = test["report"], persona_of(test)
    first_page = test.get("real_site") and test.get("site") != "paste"
    where = "on the first page" if first_page else "on this page"
    groups = report.get("groups")
    if groups is None:
        title = "We couldn’t check this page’s code"
        note = ["The page took too long to check, so there is no problem list this time."]
    elif groups:
        title, note = "What to fix", [f"Found {where} by code, not by the AI."]
    else:
        title = "No problems found by the code check"
        note = [NONE_FOUND.get(persona, f"We found no unnamed buttons, links or text boxes {where}, "
                                        "and nothing that needs a mouse."),
                "Other kinds of problems are still possible."]
    return {
        "done": bool(report["done"]),
        "verdict": t(verdict(test), lang),
        "story": _story(test, steps, lang),
        "source": _source(test, lang),
        "key_step": report.get("key_step"),
        "caption": _caption(test, steps, lang),
        "problems_title": t(title, lang),
        "problems_note": " ".join(t(part, lang) for part in note),
        "groups": _groups(groups or [], lang),
    }


def present(test, lang="en"):
    """Everything the page needs to show a test, running or finished, in one language."""
    steps = [present_step(step, number, lang) for number, step in enumerate(test["steps"], 1)]
    persona = persona_of(test)
    shown = {
        "persona": persona, "who": t(LABELS[persona], lang), "site": test.get("site"),
        "limit": test["limit"] if "limit" in test else 40,  # recorded before tests had their own limit
        "title": translate(test["title"], lang), "task": translate(test["task"], lang), "steps": steps,
        "report": present_report(test, steps, lang) if test.get("report") else None,
    }
    if test.get("recorded_on"):
        shown["recorded_on"] = translate_date(test["recorded_on"], lang)
    return shown
