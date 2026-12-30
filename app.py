"""The Open Door website.

Run:  python app.py      then open http://127.0.0.1:5000
"""
import asyncio
import base64
import hmac
import json
import re
import secrets
import threading
import time
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from flask import (Flask, Response, abort, jsonify, make_response, render_template, request, send_file, send_from_directory)
from werkzeug.middleware.proxy_fix import ProxyFix

import saved
import video
from agent import GOAL, MAX_SECONDS, MAX_STEPS, AIUnavailable, gemini_wait, run_test
from ask import ASK_LIMIT, QUICK_QUESTIONS, AskError, answer
from checks import group_problems
from fix_files import fix_in_new_process
from keyboard import MAX_TABS, check_keyboard
from low_vision import check_low_vision
from pick_recording import FEATURED, featured_folder, read_test
from reports import LABELS, present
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
    "screen-reader": {"check": None, "limit": MAX_STEPS},
    "keyboard": {"check": check_keyboard, "limit": MAX_TABS,
                 "task": "Press Tab through the page, with no mouse"},
    "low-vision": {"check": check_low_vision, "limit": None,
                   "task": "Read the page at 200% zoom and 320 pixels wide"},
}
FEATURED_NAMES = {featured_folder(site, persona).name for site in EXAMPLES for persona in PERSONAS}
LIVE_PACE = 0.6  # seconds between steps of the code checks, so people watching can follow them
KEEP_TESTS = 20  # newest tests kept in memory, so their owners can go on reading and asking
TIME_LIMIT = MAX_SECONDS + 150  # with time to finish the page check and the summary; later tests can't be blocked for longer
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
control = {}  # what is needed to stop the current test
stop_guard = threading.Lock()
last_tests = {}  # visitor -> when their last AI test ended
last_checks = {}  # visitor -> when their last test of any kind ended
# token -> a test, its pictures and its secret key. The key proves who started the test. The
# token can't be guessed either, and stands in the addresses of the test's pictures and chat.
tests = OrderedDict()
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


def run_in_background(entry, page, goal, control, person, save):
    test, pictures = entry["test"], entry["pictures"]

    def on_step(step, picture):
        if picture:
            pictures[len(test["steps"]) + 1] = picture
        test["steps"].append({**step, "picture": bool(picture)})

    def on_loop_error(loop, context):
        # Dropped website connections and leftover Gemini ones are harmless.
        error = context.get("exception")
        if not isinstance(error, ConnectionError) and str(error) != "Event loop is closed":
            loop.default_exception_handler(context)

    def on_wait(waiting):
        test["waiting"] = waiting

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
            work = run_test(page, goal=goal, real_site=test["real_site"], on_step=on_step, on_wait=on_wait)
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
        if save:
            keep(entry, goal)
        test["report_key"] = f"live-{entry['token']}"
    except asyncio.CancelledError:
        test["ending"] = "stopped" if test["stopping"] else "error"
    except SiteError as error:
        test.update(ending="site-error", error=str(error))
        if uses_ai and not test["steps"]:  # the page never opened, so the AI was never asked
            ai_used = False
            count("tests", -1)
    except AIUnavailable as error:
        print("AI service failed:", type(error.__cause__).__name__, "-", error.__cause__)
        test["ending"] = error.ending
    except asyncio.TimeoutError:
        test["ending"] = "too-long"
    except Exception as error:
        # Details stay in the terminal because they may contain account information.
        print("Test failed:", type(error).__name__, "-", error)
        test["ending"] = "error"
    finally:
        if not test["report"] and not test["ending"]:
            test["ending"] = "error"  # whatever happens, people are told that it ended
        last_checks[person] = time.monotonic()
        if ai_used:
            last_tests[person] = last_checks[person]
        test["running"] = False
        one_at_a_time.release()


def fix_in_background(entry):
    """Make a fixed copy of a pasted page. The page and its copy stay in memory only."""
    try:
        entry["fix"] = {"state": "done", **fix_in_new_process(entry["html"])}
    except Exception as error:  # no message in it, because it could hold parts of the page
        print("Fixed page not made:", type(error).__name__)
        entry["fix"] = {"state": "failed", "message": "We couldn’t make a fixed copy of this page that we can trust, "
                        "so there is nothing to download. The fixes are listed in the report."}
    finally:
        one_at_a_time.release()


def describe(report):
    alerts = [number for number, step in enumerate(report["steps"], 1) if step["alert"]]
    key_step = alerts[-1] if alerts and not report["done"] else len(report["steps"])
    return {
        "done": bool(report["done"]),
        "ended": report["ended"],
        "stuck_on": report["stuck_on"],
        "tried_all": report["tried_all"],
        "minutes": MAX_SECONDS // 60,
        "ai": report["ai"],
        "story": report["explanation"],
        "key_step": key_step,
        "key_step_is_alert": key_step in alerts,
        "groups": None if report["problems"] is None else group_problems(report["problems"]),
    }


def keep(entry, goal):
    """Save a finished test, because its visitor asked for that."""
    try:
        name, key, until = saved.save(entry["test"], entry["pictures"], goal)
        entry["test"]["saved"] = {"id": name, "delete_key": key, "until": until}
    except saved.SaveFull:
        entry["test"]["save_error"] = "There is no room to save more tests right now, so this one wasn’t saved."
    except OSError as error:
        print("Test not saved:", error)
        entry["test"]["save_error"] = "This test couldn’t be saved."


def find_report(key):
    """A finished test by its report key: a recent test, a chosen recording or a saved test."""
    kind, _, name = str(key or "").partition("-")
    if kind == "live" and name in tests and tests[name]["test"]["report"]:
        return tests[name]["test"]
    if kind == "rec" and name in FEATURED_NAMES:
        return read_test(FEATURED / name)
    return saved.load(name) if kind == "saved" else None


def find_recording(site, persona):
    """The recording chosen with pick_recording.py, or None. Visitors' tests are never used."""
    folder = featured_folder(site, persona)
    return folder if read_test(folder) else None


def say(status=200, message="", **more):
    """An answer with a message for the visitor."""
    return jsonify(message=message, **more), status


@app.before_request
def tidy():
    saved.sweep()


@app.after_request
def keep_private(answer):
    # A report's address is its only lock, so it must not leak to other sites or search engines.
    answer.headers["Referrer-Policy"] = "no-referrer"
    if request.path.startswith(("/report/", "/picture/", "/status", "/fix")):
        answer.headers["X-Robots-Tag"] = "noindex"
        answer.headers["Cache-Control"] = "private, no-store"
    return answer


@app.get("/")
def home():
    recorded = {who: {site: find_recording(site, who) is not None for site in EXAMPLES} for who in PERSONAS}
    any_recorded = any(any(sites.values()) for sites in recorded.values())
    return render_template("index.html", tasks=TASKS, recorded=recorded, any_recorded=any_recorded, labels=LABELS,
                           paste_limit=PASTE_LIMIT, keep_days=saved.KEEP_DAYS)


@app.post("/test")
def start_test():
    global current, control
    choice = request.get_json(silent=True) or {}
    site = choice.get("site")
    persona = choice.get("persona") or "screen-reader"
    if persona not in PERSONAS:
        return say(400, "Choose who the page should be tested for.")
    uses_ai = persona == "screen-reader"
    if site in EXAMPLES:
        page, title, task, goal = EXAMPLES[site]["path"], EXAMPLES[site]["title"], "Request 2 blankets", GOAL
    elif site in ("link", "paste"):
        task = goal = " ".join(str(choice.get("task") or "").split())[:200]
        link = str(choice.get("link") or "").strip()
        html = str(choice.get("html") or "")
        if site == "link" and not link:
            return say(400, "Paste a website link, or choose one of our examples.", field="link")
        if site == "paste":
            if not html.strip():
                return say(400, "Paste your page’s HTML first.", field="html")
            if len(html.encode("utf-8", "replace")) > PASTE_LIMIT:
                return say(400, f"That page is too big. The most you can paste is {PASTE_LIMIT // 1000} KB.",
                           field="html")
            if not re.search(r"<[a-zA-Z!]", html):
                return say(400, "That doesn’t look like HTML. Open your page, press Ctrl+U to see its code, "
                                "then copy all of it.", field="html")
        if uses_ai and not task:
            return say(400, "Choose a task, or type your own.", field="own-task")
        if site == "paste":
            page, title = PastedPage(html), "Your pasted page"
        else:
            try:
                page = title = check_link(link)
            except SiteError as error:
                return say(400, str(error), field="link")
    else:
        return say(400, "Choose a website to test.")
    if not uses_ai:
        task = goal = PERSONAS[persona]["task"]

    if not one_at_a_time.acquire(blocking=False):
        return say(409, "A test is running. You can start yours when it finishes.")
    person = request.remote_addr
    refusal = why_not_now(person, uses_ai)
    if refusal:
        one_at_a_time.release()
        return say(429, refusal)
    if uses_ai:
        count("tests")
    key, token = secrets.token_urlsafe(), secrets.token_urlsafe(16)
    control = {"key": key}
    current = {
        "id": current["id"] + 1, "running": True, "site": site, "title": title, "task": task,
        "persona": persona, "limit": PERSONAS[persona]["limit"],
        "real_site": site not in EXAMPLES, "steps": [], "waiting": False, "report": None, "error": None, "report_key": None,
        "ending": None, "stopping": False, "saved": None, "save_error": None,
    }
    tests[token] = entry = {"test": current, "pictures": {}, "key": key, "token": token,
                            "html": html if site == "paste" else None, "fix": None}
    while len(tests) > KEEP_TESTS:
        tests.popitem(last=False)
    save = choice.get("save") is True
    threading.Thread(target=run_in_background, args=(entry, page, goal, control, person, save), daemon=True).start()
    return jsonify(message="Test started", id=current["id"], stop_key=key), 202


@app.post("/stop")
def stop_test():
    key = (request.get_json(silent=True) or {}).get("stop_key")
    with stop_guard:
        # The app is public, so one visitor must not be able to stop another's test.
        if not key or key != control.get("key"):
            return say(403, "Only the person who started this test can stop it.")
        # A second cancel would interrupt the browser while it closes.
        if current["running"] and not current["stopping"]:
            current["stopping"] = True
            if "task" in control:
                control["loop"].call_soon_threadsafe(control["task"].cancel)
    return say(202, "Stopping")


def my_entry():
    """The test this visitor started, going by its secret key, or None."""
    number, key = request.args.get("id", type=int), request.headers.get("X-Test-Key", "")
    entry = next((entry for entry in list(tests.values()) if entry["test"]["id"] == number), None)
    return entry if entry and hmac.compare_digest(entry["key"].encode(), key.encode()) else None


def shown_as(test, pictures, report_key, **more):
    """A finished or running test, ready for the page to play."""
    return {**present(test), "pictures": pictures, "report_key": report_key, **more}


@app.get("/status")
def status():
    """The test itself for whoever started it. Everyone else learns only whether one is running."""
    entry = my_entry()
    if not entry:
        return jsonify(mine=False, running=current["running"] or one_at_a_time.locked())
    test = entry["test"]
    return jsonify(shown_as(
        test, f"/picture/{entry['token']}", test["report_key"], mine=True, id=test["id"], running=test["running"], waiting=test["waiting"],
        saved=test["saved"], save_error=test["save_error"]))


@app.route("/fix", methods=["GET", "POST"])
def fixed_page():
    """POST starts making a fixed copy of a pasted page; GET says how it is going."""
    entry = my_entry()
    if not entry:
        return say(404, "This test is no longer available. Run it again to get a fixed page.")
    if not entry["html"] or not entry["test"]["report"]:
        return say(400, "Open Door can only make a fixed copy of a page that you pasted.")
    if request.method == "POST" and not entry["fix"]:
        if not one_at_a_time.acquire(blocking=False):
            return say(409, "Open Door is busy with a test. Please try again in a minute.")
        entry["fix"] = {"state": "making"}
        threading.Thread(target=fix_in_background, args=(entry,), daemon=True).start()
    return jsonify(entry["fix"] or {"state": "none"})


@app.get("/picture/<token>/<int:step>.jpg")
def picture(token, step):
    if token not in tests or step not in tests[token]["pictures"]:
        abort(404)
    return Response(tests[token]["pictures"][step], mimetype="image/jpeg")


@app.get("/recording/<site>/<persona>")
def recording(site, persona):
    folder = find_recording(site, persona) if site in EXAMPLES and persona in PERSONAS else None
    test = folder and read_test(folder)
    if not test:
        return say(404, "There is no recording of this test yet.")
    return jsonify(shown_as(test, f"/recorded/{folder.name}", f"rec-{folder.name}"))


# ---- Saved tests ----

def saved_test(name):
    """A saved test and its folder. Stops with "not found" if it was deleted or has expired."""
    folder, test = saved.folder_of(name), saved.load(name)
    if not folder or not test:
        abort(404)
    return folder, test


def file_name(test, ending):
    return f"open-door-{test['persona']}-{test['site']}.{ending}"


@app.get("/report/<name>")
def report_page(name):
    test = saved.load(name)
    if not test:
        return render_template("gone.html", keep_days=saved.KEEP_DAYS), 404
    return render_template("report.html", test=shown_as(
        test, f"/report/{name}", f"saved-{name}", saved={"id": name, "until": test["expires_on"]}))


@app.get("/report/<name>/<int:step>.jpg")
def saved_picture(name, step):
    folder, _ = saved_test(name)
    return send_from_directory(folder, f"{step}.jpg")


@app.post("/report/<name>/delete")
def delete_report(name):
    if not saved.folder_of(name):
        return say(404, "This saved test is no longer available.")
    if not saved.delete(name, (request.get_json(silent=True) or {}).get("key")):
        return say(403, "Only the person who saved this test can delete it.")
    return say(200, "The saved test was deleted. Its link no longer works.")


@app.get("/report/<name>/replay.html")
def replay(name):
    folder, test = saved_test(name)
    shown = present(test)
    images = [base64.b64encode((folder / f"{n}.jpg").read_bytes()).decode()
              if (folder / f"{n}.jpg").exists() else None for n in range(1, len(shown["steps"]) + 1)]
    page = make_response(render_template("replay.html", test=shown, report=shown["report"], images=images))
    page.headers["Content-Disposition"] = f'attachment; filename="{file_name(test, "html")}"'
    return page


@app.route("/report/<name>/video", methods=["GET", "POST"])
def video_state(name):
    """POST starts making the video; GET says how it is going."""
    folder, test = saved_test(name)
    state = video.start(test, folder) if request.method == "POST" else video.state(folder)
    if state == "busy":
        return say(429, "Another video is being made. Please try again in a minute.")
    return jsonify(state=state, silent=video.why_silent(folder) if state == "ready" else None)


@app.get("/report/<name>/video.mp4")
def video_file(name):
    folder, test = saved_test(name)
    target = video.best(folder)
    if not target:
        abort(404)
    return send_file(target, mimetype="video/mp4", as_attachment=True, download_name=file_name(test, "mp4"))


@app.get("/ask")
def chat_so_far():
    key = request.args.get("report")
    if not find_report(key):
        return say(404, "This report is no longer available. Run the test again to ask about it.")
    history = chats.get((request.remote_addr, key), [])
    return jsonify(history=history, left=ASK_LIMIT - len(history),
                   quick=QUICK_QUESTIONS)


@app.post("/ask")
def ask_about_report():
    choice = request.get_json(silent=True) or {}
    key, person = choice.get("report"), request.remote_addr
    test = find_report(key)
    if not test:
        return say(404, "This report is no longer available. Run the test again to ask about it.")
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
        return say(429, refusal, left=ASK_LIMIT - len(history))
    try:
        question, reply = answer(test, history, choice.get("question"))
    except AskError as error:
        return say(400, str(error), left=ASK_LIMIT - len(history))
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
    if folder not in FEATURED_NAMES:
        abort(404)
    return send_from_directory(FEATURED, f"{folder}/{step}.jpg")


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000)
