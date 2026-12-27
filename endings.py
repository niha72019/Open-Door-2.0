"""Why a test ended, in plain words, with what to try next. A test never stops without one of these."""
NOTHING_WRONG = "This says nothing about the website."
OTHER_TESTS = "The keyboard-only and low vision tests don’t use the AI, so you can run those now."

# kind: (headline, what happened, what to try next)
ENDINGS = {
    "finished": ("The test finished", "It ran to the end.", "Read the results below, and test again after any changes."),
    "stuck": ("The AI got stuck", "It couldn’t find a way to go on, so it ended the test itself.",
              "The last steps show where it got stuck. Fix the problems below, then test again."),
    "mistaken": ("The AI thought it had finished, but it hadn’t",
                 "It ended the test itself, but the page never received the request.",
                 "Look at the last steps to see what misled it. Fix the problems below, then test again."),
    "silent": ("The AI stopped without saying why", "It stopped pressing keys before the task was done.",
               "Run the test again. If it stops in the same place, look at the last step for the cause."),
    "exploring": ("The AI kept exploring without trying anything", "It went through the whole page three times, but never "
                  "pressed Enter on an item or typed anything, even after two reminders. So Open Door ended the test, and "
                  "it isn’t certain that the task is impossible.",
                  "Run the test again, because the AI may act differently next time."),
    "gave-up": ("The AI gave up too early", "It said it was stuck while there were still buttons and links it could reach and "
                "hadn’t tried, and it didn’t go on when reminded. So it isn’t certain that the task is impossible.",
                "Run the test again, because the AI may act differently next time."),
    "steps": ("The test hit the {limit}-step limit", "Every test stops after {limit} steps, so it isn’t certain that the "
              "task is impossible. More steps might have helped.",
              "Try a smaller task, or start from a page closer to the goal."),
    "time": ("The test hit the {minutes}-minute time limit", "The AI was still working when its time ran out, so it isn’t certain "
             "that the task is impossible.", "Run it again, as the website or the AI may have been slow. You can also try "
             "a smaller task."),
    "too-long": ("The test took too long", "It didn’t finish in time, so it was stopped before there were results. "
                 "The website may be slow or very large.", "Try again in a few minutes, or test a simpler page of the site."),
    "quota": ("The AI’s quota ran out", "Google Gemini has a limit on how much it can be used, and it was reached during "
              f"the test. {NOTHING_WRONG}", "Try again in a few minutes. If this happens again, today’s quota is used up, "
              f"so come back tomorrow. {OTHER_TESTS}"),
    "busy": ("The AI was too busy", f"Google Gemini is overloaded and turned us away. {NOTHING_WRONG}",
             f"Try again in a few minutes. {OTHER_TESTS}"),
    "ai-error": ("The AI stopped answering", f"Something went wrong between Open Door and the AI. {NOTHING_WRONG}",
                 f"Try again in a minute. {OTHER_TESTS}"),
    "site-error": ("The page couldn’t be tested", None, None),  # the reason, and what to do, come from safety.py
    "error": ("Something went wrong in Open Door", f"The test hit an unexpected error. {NOTHING_WRONG}",
              "Try again in a minute. If it happens again, try a different page."),
    "stopped": ("You stopped the test", "It ended early because you chose Stop test, so there are no results.",
                "Start the test again when you’re ready."),
}
# When our code ended the test because the AI was going in circles (see stuck.py).
CIRCLES = ("{message} was still showing after the AI had gone through the whole page twice and heard nothing new, "
           "so Open Door ended the test.")
TRIED_ALL = "The AI tried every button and link it could reach. "  # not known for tests saved before this rule
# The same endings, for the tests made of plain code.
FOR_CHECKS = {
    "stuck": ("The keyboard got stuck", "Tab stopped moving through the page, so the rest couldn’t be checked.",
              "Fix the place where the keyboard is trapped, then test again to check the rest of the page."),
    "steps": ("The test hit the {limit}-press limit", "Every test stops after {limit} presses of Tab, so the rest of the "
              "page wasn’t checked.", "Fix what was found so far. To check the rest, test a shorter page, or paste the "
              "HTML of the part that was missed."),
}


def why_it_ended(test, quote=True):
    """{kind, title, text, next} for a test that is over, or None while it is running.

    With quote=False, the text has only our own words and nothing that came from the website.
    """
    report, persona = test.get("report"), test.get("persona") or "screen-reader"
    if report:
        kind = "finished" if report["done"] and persona == "screen-reader" else report.get("ended") or "finished"
        if kind == "finished" and not report["done"] and persona == "screen-reader":
            kind = "stuck"  # tests saved before this was recorded
    else:
        kind = test.get("ending")
        if not kind:
            return None
    words = ENDINGS.get(kind) or ENDINGS["error"]
    if persona != "screen-reader":
        words = FOR_CHECKS.get(kind, words)
    title, text, next_step = words
    if kind == "finished":
        if persona == "screen-reader":
            text = "The AI finished the task."
        if report["done"] and not report.get("groups"):
            next_step = "There is nothing to fix from this test. Try another kind of visitor, or another page."
    if kind == "stuck" and report.get("stuck_on"):
        message = report["stuck_on"]
        message = message if len(message) <= 160 else message[:160].rstrip() + "…"
        text = CIRCLES.format(message=f"The message “{message}”" if quote else "A message on the page")
    if kind == "stuck" and report and report.get("tried_all"):
        text = TRIED_ALL + text
    if report and not report.get("groups"):  # there is no list of problems to point to
        next_step = next_step.replace("Fix the problems below, then test again.", "Then test again after any changes.")
    if kind == "site-error":
        text, next_step = test["error"], ""
    # Only old recordings have no limits of their own, and theirs were 40 steps and 3 minutes.
    minutes = (report or {}).get("minutes") or 3
    return {"kind": kind, "title": title.format(limit=test.get("limit") or 40, minutes=minutes),
            "text": text.format(limit=test.get("limit") or 40) if kind == "steps" else text, "next": next_step}
