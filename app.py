"""The Open Door website.

Run:  python app.py      then open http://127.0.0.1:5000
"""
import asyncio
import json
import re
import secrets
import shutil
import threading
import time
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, Response, abort, jsonify, render_template, request, send_from_directory
from werkzeug.middleware.proxy_fix import ProxyFix

from agent import GOAL, MAX_STEPS, AIUnavailable, gemini_wait, run_test
from ask import ASK_LIMIT, QUICK_QUESTIONS, AskError, answer
from checks import group_problems
from keyboard import MAX_TABS, check_keyboard
from low_vision import check_low_vision
from safety import PastedPage, SiteError, check_link

ROOT = Path(__file__).parent
EXAMPLES = {
    "broken": {"title": "Our example: a blanket charity with hidden problems", "path": ROOT / "pages/broken.html"},
    "fixed": {"title": "Our example, fixed: the same charity after repairs", "path": ROOT / "pages/fixed.html"},
}
PASTE_LIMIT = 500_000  # bytes of HTML, the most that can be pasted
TASKS = ["Find how to donate", "Find the contact page", "Find how to ask for help"]
# Who the page is tested for. Only the screen reader test uses the AI.
PERSONAS = {
    "screen-reader": {"label": "Screen reader", "check": None, "limit": MAX_STEPS},
    "keyboard": {"label": "Keyboard only", "check": check_keyboard, "limit": MAX_TABS,
                 "task": "Press Tab through the page, with no mouse"},
    "low-vision": {"label": "Low vision", "check": check_low_vision, "limit": None,
                   "task": "Read the page at 200% zoom and 320 pixels wide"},
}
LIVE_PACE = 0.6  # seconds between steps of the code checks, so people watching can follow them
RECORDINGS = ROOT / "recordings"
KEEP_RECORDINGS = 3  # newest code-check recordings kept for each example, as anyone can make them
TIME_LIMIT = 300  # seconds, so a silent AI service cannot block later tests
TESTS_PER_DAY = 15
WAIT_SECONDS = 120  # for each visitor, counted from the end of their last test
CHECK_WAIT_SECONDS = 20  # the same, for tests without the AI, which cost nothing to run
USAGE_FILE = ROOT / "usage.json"  # keeps the daily counts when the app restarts
QUESTIONS_PER_DAY = 200  # questions about reports, counted apart from the live tests
ASK_WAIT_LIMIT = 30  # seconds; a question waiting longer for its turn is turned away

load_dotenv(ROOT / ".env")
app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 6 * PASTE_LIMIT + 10_000  # JSON can write one character as six
# Use the visitor's address reported by nginx, trusting that one proxy only.
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=0)
one_at_a_time = threading.Lock()
current = {"id": 0, "running": False}
screenshots = {}
control = {}  # what is needed to stop the current test
stop_guard = threading.Lock()
last_tests = {}  # visitor -> when their last AI test ended
last_checks = {}  # visitor -> when their last test of any kind ended
finished = OrderedDict()  # report key -> a finished live test, for questions about it
chats = OrderedDict()  # (visitor, report key) -> their questions and answers
asking = set()  # visitors waiting for an answer
chat_guard = threading.Lock()


def read_usage():
    try:
        usage = json.loads(USAGE_FILE.read_text(encoding="utf-8"))
        return {"day": str(usage["day"]), "tests": int(usage["tests"]), "questions": int(usage.get("questions", 0))}
    except (OSError, ValueError, KeyError, TypeError):
        return {"day": "", "tests": 0, "questions": 0}


usage = read_usage()


def new_day():
    today = f"{datetime.now(timezone.utc):%Y-%m-%d}"
    if usage["day"] != today:
        usage.update(day=today, tests=0, questions=0)


def why_not_now(person, uses_ai):
    """The reason this visitor cannot start a live test now, or None."""
    now = time.monotonic()
    for ended, wait in ((last_tests, WAIT_SECONDS), (last_checks, CHECK_WAIT_SECONDS)):
        for old in [name for name, when in ended.items() if now - when >= wait]:
            del ended[old]
    if not uses_ai:
        if person in last_checks:
            left = max(1, round(last_checks[person] + CHECK_WAIT_SECONDS - now))
            return f"Please wait {left} more second{'' if left == 1 else 's'} before your next test."
        return None
    new_day()
    can_watch = any(find_recording(site, who) for site in EXAMPLES for who in PERSONAS)
    if usage["tests"] >= TESTS_PER_DAY:
        return (f"All {TESTS_PER_DAY} live AI tests for today have been used. Please come back tomorrow, "
                "or test for keyboard-only or low vision visitors, which don’t use the AI"
                + (". You can also watch a recorded test below." if can_watch else "."))
    if person in last_tests:
        left = max(1, round(last_tests[person] + WAIT_SECONDS - now))
        return (f"Please wait {left} more second{'' if left == 1 else 's'} before your next live AI test."
                + (" You can watch a recorded test while you wait." if can_watch else ""))
    return None


def count(kind, change=1):
    usage[kind] = max(0, usage[kind] + change)
    try:
        USAGE_FILE.write_text(json.dumps(usage), encoding="utf-8")
    except OSError as error:
        print("Daily count not saved:", error)


def pasted_page_note(html):
    """A warning when a pasted page points to stylesheets that only its own website can find."""
    if re.search(r"<base\s[^>]*href", html, re.I):
        return None
    for tag in re.findall(r"<link\s[^>]*>", html, re.I):
        link = re.search(r"""href\s*=\s*["']?([^"'\s>]+)""", tag, re.I)
        if "stylesheet" in tag.lower() and link and not re.match(r"https?:|data:", link[1], re.I):
            return ("Some of this page’s styles couldn’t load, because their links only work on its own website, "
                    "so it may have looked different here.")
    return None


def run_in_background(test, pictures, page, goal, control, person):
    def on_step(step, picture):
        if picture:
            pictures[len(test["steps"]) + 1] = picture
        test["steps"].append({**step, "picture": bool(picture)})

    def on_loop_error(loop, context):
        # Dropped website connections and leftover Gemini ones are harmless.
        error = context.get("exception")
        if not isinstance(error, ConnectionError) and str(error) != "Event loop is closed":
            loop.default_exception_handler(context)

    async def run():
        loop = asyncio.get_running_loop()
        loop.set_exception_handler(on_loop_error)
        with stop_guard:
            if test["stopping"]:
                raise asyncio.CancelledError
            control.update(loop=loop, task=asyncio.current_task())
        check = PERSONAS[test["persona"]]["check"]
        if check:
            work = check(page, real_site=test["real_site"], on_step=on_step, pace=LIVE_PACE)
        else:
            work = run_test(page, goal=goal, real_site=test["real_site"], on_step=on_step)
        try:
            return await asyncio.wait_for(work, TIME_LIMIT)
        finally:
            with stop_guard:
                control.pop("task")

    uses_ai = test["persona"] == "screen-reader"
    ai_used = uses_ai
    try:
        report = asyncio.run(run())
        if test["stopping"]:
            raise asyncio.CancelledError
        if uses_ai:
            test["report"] = describe(report)
        else:
            test["report"] = {key: value for key, value in report.items() if key != "steps"}
        if isinstance(page, PastedPage):
            test["report"]["note"] = pasted_page_note(page.html)
        # Pasted pages may be private, so they are never saved. Code checks of real
        # sites cost nothing, so recording them all could fill the disk.
        elif uses_ai or test["site"] in EXAMPLES:
            test["recorded"] = save_recording(test, pictures, goal)
        remember(test)
    except asyncio.CancelledError:
        test["stopped"] = True
    except SiteError as error:
        test["error"] = str(error)
        if uses_ai and not test["steps"]:  # the page never opened, so the AI was never asked
            ai_used = False
            count("tests", -1)
    except AIUnavailable as error:
        print("AI service failed:", type(error.__cause__).__name__, "-", error.__cause__)
        test["error"] = str(error)
    except asyncio.TimeoutError:
        test["error"] = "The test took too long and was stopped. Please try again."
    except Exception as error:
        # Details stay in the terminal because they may contain account information.
        print("Test failed:", type(error).__name__, "-", error)
        test["error"] = "The test could not finish. Please try again in a minute."
    finally:
        last_checks[person] = time.monotonic()
        if ai_used:
            last_tests[person] = last_checks[person]
        test["running"] = False
        one_at_a_time.release()


def describe(report):
    alerts = [number for number, step in enumerate(report["steps"], 1) if step["alert"]]
    key_step = alerts[-1] if alerts and not report["done"] else len(report["steps"])
    return {
        "done": bool(report["done"]),
        "ended": report["ended"],
        "story": report["explanation"],
        "key_step": key_step,
        "key_step_is_alert": key_step in alerts,
        "groups": None if report["problems"] is None else group_problems(report["problems"]),
    }


def save_recording(test, pictures, goal):
    now = datetime.now()
    folder = RECORDINGS / f"{now:%Y%m%d-%H%M%S}-{test['site']}-{test['persona']}"
    kept = ("site", "persona", "limit", "title", "task", "real_site", "steps", "report")
    details = {**{key: test[key] for key in kept}, "goal": goal, "recorded_on": f"{now.day} {now:%B %Y}"}
    try:
        folder.mkdir(parents=True)
        for number, picture in pictures.items():
            (folder / f"{number}.jpg").write_bytes(picture)
        # Written last, so a folder with test.json is always complete.
        (folder / "test.json").write_text(json.dumps(details, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError as error:
        print("Recording not saved:", error)
        return False
    if test["persona"] != "screen-reader":
        for old in recordings_of(test["site"], test["persona"])[KEEP_RECORDINGS:]:
            shutil.rmtree(old, ignore_errors=True)
    return True


def recordings_of(site, persona):
    """Timed recordings of one example for one visitor, newest first."""
    found = RECORDINGS.glob(f"[0-9]*-{site}-{persona}")
    if persona == "screen-reader":  # made before tests had personas
        found = [*found, *RECORDINGS.glob(f"[0-9]*-{site}")]
    return sorted(found, reverse=True)


def remember(test):
    """Keep a finished live test, so people can ask about it after the next one starts."""
    key = f"live-{test['id']}"
    finished[key] = {name: test[name] for name in ("site", "persona", "title", "task", "real_site", "report")}
    while len(finished) > 20:
        finished.popitem(last=False)
    test["report_key"] = key


def find_report(key):
    """A finished test by its report key: a recent live test or a recording."""
    key = str(key or "")
    if key in finished:
        return finished[key]
    name = key.removeprefix("rec-")
    if key.startswith("rec-") and re.fullmatch(r"[A-Za-z0-9_-]+", name):
        try:
            return {"persona": "screen-reader",
                    **json.loads((RECORDINGS / name / "test.json").read_text(encoding="utf-8"))}
        except (OSError, ValueError):
            pass
    return None


def find_recording(site, persona):
    """The chosen recording of an example for one visitor, or else the newest one."""
    chosen = [RECORDINGS / f"example-{site}-{persona}"]
    if persona == "screen-reader":
        chosen.append(RECORDINGS / f"example-{site}")
    return next((folder for folder in [*chosen, *recordings_of(site, persona)]
                 if (folder / "test.json").exists()), None)


@app.get("/")
def home():
    recorded = {who: {site: find_recording(site, who) is not None for site in EXAMPLES} for who in PERSONAS}
    labels = {who: persona["label"] for who, persona in PERSONAS.items()}
    any_recorded = any(any(sites.values()) for sites in recorded.values())
    return render_template("index.html", tasks=TASKS, max_steps=MAX_STEPS, recorded=recorded, labels=labels,
                           any_recorded=any_recorded, paste_limit=PASTE_LIMIT)


@app.post("/test")
def start_test():
    global current, screenshots, control
    choice = request.get_json(silent=True) or {}
    site = choice.get("site")
    persona = choice.get("persona") or "screen-reader"
    if persona not in PERSONAS:
        return jsonify(message="Choose who the page should be tested for."), 400
    uses_ai = persona == "screen-reader"
    if site in EXAMPLES:
        page, title, task, goal = EXAMPLES[site]["path"], EXAMPLES[site]["title"], "Request 2 blankets", GOAL
    elif site in ("link", "paste"):
        task = goal = " ".join(str(choice.get("task") or "").split())[:200]
        link = str(choice.get("link") or "").strip()
        html = str(choice.get("html") or "")
        if site == "link" and not link:
            return jsonify(message="Paste a website link, or choose one of our examples.", field="link"), 400
        if site == "paste":
            if not html.strip():
                return jsonify(message="Paste your page’s HTML first.", field="html"), 400
            if len(html.encode("utf-8", "replace")) > PASTE_LIMIT:
                return jsonify(message=f"That page is too big. The most you can paste is {PASTE_LIMIT // 1000} KB.",
                               field="html"), 400
            if not re.search(r"<[a-zA-Z!]", html):
                return jsonify(message="That doesn’t look like HTML. Open your page, press Ctrl+U to see its code, "
                                       "then copy all of it.", field="html"), 400
        if uses_ai and not task:
            return jsonify(message="Choose a task, or type your own.", field="own-task"), 400
        if site == "paste":
            page, title = PastedPage(html), "Your pasted page"
        else:
            try:
                page = title = check_link(link)
            except SiteError as error:
                return jsonify(message=str(error), field="link"), 400
    else:
        return jsonify(message="Choose a website to test."), 400
    if not uses_ai:
        task = goal = PERSONAS[persona]["task"]

    if not one_at_a_time.acquire(blocking=False):
        return jsonify(message="A test is already running"), 409
    person = request.remote_addr
    refusal = why_not_now(person, uses_ai)
    if refusal:
        one_at_a_time.release()
        return jsonify(message=refusal), 429
    if uses_ai:
        count("tests")
    screenshots = {}
    control = {"key": secrets.token_urlsafe()}
    number = current["id"] + 1
    current = {
        "id": number, "running": True, "site": site, "title": title, "task": task,
        "persona": persona, "limit": PERSONAS[persona]["limit"],
        "real_site": site not in EXAMPLES, "steps": [], "report": None, "error": None,
        "pictures": f"/picture/{number}", "recorded": False, "report_key": None,
        "stopping": False, "stopped": False,
    }
    details = (current, screenshots, page, goal, control, person)
    threading.Thread(target=run_in_background, args=details, daemon=True).start()
    return jsonify(message="Test started", id=number, stop_key=control["key"]), 202


@app.post("/stop")
def stop_test():
    key = (request.get_json(silent=True) or {}).get("stop_key")
    with stop_guard:
        # The app is public, so one visitor must not be able to stop another's test.
        if not key or key != control.get("key"):
            return jsonify(message="Only the person who started this test can stop it."), 403
        # A second cancel would interrupt the browser while it closes.
        if current["running"] and not current["stopping"]:
            current["stopping"] = True
            if "task" in control:
                control["loop"].call_soon_threadsafe(control["task"].cancel)
    return jsonify(message="Stopping"), 202


@app.get("/status")
def status():
    return jsonify(current)


@app.get("/picture/<int:test_id>/<int:step>.jpg")
def picture(test_id, step):
    if test_id != current["id"] or step not in screenshots:
        abort(404)
    return Response(screenshots[step], mimetype="image/jpeg")


@app.get("/recording/<site>/<persona>")
def recording(site, persona):
    folder = find_recording(site, persona) if site in EXAMPLES and persona in PERSONAS else None
    if not folder:
        return jsonify(message="There is no recording of this test yet."), 404
    details = json.loads((folder / "test.json").read_text(encoding="utf-8"))
    return jsonify({"persona": "screen-reader", **details, "pictures": f"/recorded/{folder.name}",
                    "report_key": f"rec-{folder.name}"})


@app.get("/ask")
def chat_so_far():
    key = request.args.get("report")
    if not find_report(key):
        return jsonify(message="This report is no longer available. Run the test again to ask about it."), 404
    history = chats.get((request.remote_addr, key), [])
    return jsonify(history=history, left=ASK_LIMIT - len(history), quick=QUICK_QUESTIONS)


@app.post("/ask")
def ask_about_report():
    choice = request.get_json(silent=True) or {}
    key, person = choice.get("report"), request.remote_addr
    test = find_report(key)
    if not test:
        return jsonify(message="This report is no longer available. Run the test again to ask about it."), 404
    with chat_guard:
        history = chats.get((person, key), [])
        new_day()
        if len(history) >= ASK_LIMIT:
            refusal = f"You’ve asked all {ASK_LIMIT} questions about this report."
        elif usage["questions"] >= QUESTIONS_PER_DAY:
            refusal = "All of today’s questions have been used. Please come back tomorrow."
        elif person in asking:
            refusal = "Please wait for the answer to your last question."
        elif gemini_wait() > ASK_WAIT_LIMIT:
            refusal = "The AI is busy right now. Please try again in a minute."
        else:
            refusal = None
            asking.add(person)
    if refusal:
        return jsonify(message=refusal, left=ASK_LIMIT - len(history)), 429
    try:
        question, reply = answer(test, history, choice.get("question"))
    except AskError as error:
        return jsonify(message=str(error), left=ASK_LIMIT - len(history)), 400
    finally:
        with chat_guard:
            asking.discard(person)
    with chat_guard:
        history = chats.pop((person, key), []) + [{"question": question, "answer": reply}]
        chats[(person, key)] = history  # moved to the end, so the oldest chats are dropped first
        while len(chats) > 500:
            chats.popitem(last=False)
        count("questions")
    return jsonify(answer=reply, question=question, left=ASK_LIMIT - len(history))


@app.get("/recorded/<folder>/<int:step>.jpg")
def recorded_picture(folder, step):
    return send_from_directory(RECORDINGS, f"{folder}/{step}.jpg")


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000)
