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
from functools import partial
from pathlib import Path

from dotenv import load_dotenv
from flask import (Flask, Response, abort, jsonify, make_response, render_template, request, send_file,
                   send_from_directory)
from werkzeug.middleware.proxy_fix import ProxyFix

import saved
import video
from agent import GOAL, MAX_STEPS, AIUnavailable, gemini_wait, run_test
from ask import ASK_LIMIT, QUICK_QUESTIONS, AskError, answer
from checks import group_problems
from keyboard import MAX_TABS, check_keyboard
from low_vision import check_low_vision
from reports import LABELS, present
from safety import PastedPage, SiteError, check_link
from words import HINDI, LANGUAGES, t, translate, translate_date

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
LIVE_PACE = 0.6  # seconds between steps of the code checks, so people watching can follow them
RECORDINGS = ROOT / "recordings"
KEEP_TESTS = 20  # newest tests kept in memory, so their owners can go on reading and asking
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
        if save:
            keep(entry, goal)
        test["report_key"] = f"live-{entry['token']}"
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


def read_recording(folder):
    try:
        return json.loads((folder / "test.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def find_report(key):
    """A finished test by its report key: a recent test, a chosen recording or a saved test."""
    kind, _, name = str(key or "").partition("-")
    if kind == "live" and name in tests and tests[name]["test"]["report"]:
        return tests[name]["test"]
    if kind == "rec" and re.fullmatch(r"example-[a-z-]+", name):
        return read_recording(RECORDINGS / name)
    return saved.load(name) if kind == "saved" else None


def find_recording(site, persona):
    """The recording chosen with pick_recording.py, or None. Visitors' tests are never used."""
    chosen = [RECORDINGS / f"example-{site}-{persona}"]
    if persona == "screen-reader":  # chosen before tests had personas
        chosen.append(RECORDINGS / f"example-{site}")
    return next((folder for folder in chosen if (folder / "test.json").exists()), None)


def language():
    """The language asked for, or the one this browser used last."""
    asked = request.args.get("lang") or request.cookies.get("lang")
    return asked if asked in LANGUAGES else "en"


def say(status=200, message="", **more):
    """An answer with a message, in the visitor's language."""
    return jsonify(message=translate(message, language()), **more), status


def show_page(template, status=200, **values):
    lang = language()
    page = make_response(render_template(template, lang=lang, languages=LANGUAGES, t=partial(t, lang=lang),
                                         words=HINDI if lang == "hi" else {}, labels=LABELS, **values), status)
    page.set_cookie("lang", lang, max_age=365 * 24 * 3600, samesite="Lax")
    return page


@app.before_request
def tidy():
    saved.sweep()


@app.after_request
def keep_private(answer):
    # A report's address is its only lock, so it must not leak to other sites or search engines.
    answer.headers["Referrer-Policy"] = "no-referrer"
    if request.path.startswith(("/report/", "/picture/", "/status")):
        answer.headers["X-Robots-Tag"] = "noindex"
        answer.headers["Cache-Control"] = "private, no-store"
    return answer


@app.get("/")
def home():
    recorded = {who: {site: find_recording(site, who) is not None for site in EXAMPLES} for who in PERSONAS}
    any_recorded = any(any(sites.values()) for sites in recorded.values())
    return show_page("index.html", tasks=TASKS, recorded=recorded, any_recorded=any_recorded,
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
        "real_site": site not in EXAMPLES, "steps": [], "report": None, "error": None, "report_key": None,
        "stopping": False, "stopped": False, "saved": None, "save_error": None,
    }
    tests[token] = entry = {"test": current, "pictures": {}, "key": key, "token": token}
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


def shown_as(test, pictures, report_key, **more):
    """A finished or running test, ready for the page to play."""
    return {**present(test, language()), "pictures": pictures, "report_key": report_key, **more}


@app.get("/status")
def status():
    """The test itself for whoever started it. Everyone else learns only whether one is running."""
    number, key = request.args.get("id", type=int), request.headers.get("X-Test-Key", "")
    entry = next((entry for entry in list(tests.values()) if entry["test"]["id"] == number), None)
    if not entry or not hmac.compare_digest(entry["key"].encode(), key.encode()):
        return jsonify(mine=False, running=current["running"])
    test, lang = entry["test"], language()
    return jsonify(shown_as(
        test, f"/picture/{entry['token']}", test["report_key"], mine=True, id=test["id"], running=test["running"],
        stopped=test["stopped"], error=translate(test["error"], lang),
        saved=test["saved"] and {**test["saved"], "until": translate_date(test["saved"]["until"], lang)},
        save_error=translate(test["save_error"], lang)))


@app.get("/picture/<token>/<int:step>.jpg")
def picture(token, step):
    if token not in tests or step not in tests[token]["pictures"]:
        abort(404)
    return Response(tests[token]["pictures"][step], mimetype="image/jpeg")


@app.get("/recording/<site>/<persona>")
def recording(site, persona):
    folder = find_recording(site, persona) if site in EXAMPLES and persona in PERSONAS else None
    test = folder and read_recording(folder)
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
        return show_page("gone.html", 404, keep_days=saved.KEEP_DAYS)
    return show_page("report.html", test=shown_as(
        test, f"/report/{name}", f"saved-{name}", saved={"id": name, "until": translate_date(test["expires_on"], language())}))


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
    lang = language()
    shown = present(test, lang)
    images = [base64.b64encode((folder / f"{n}.jpg").read_bytes()).decode()
              if (folder / f"{n}.jpg").exists() else None for n in range(1, len(shown["steps"]) + 1)]
    page = make_response(render_template("replay.html", lang=lang, t=partial(t, lang=lang), test=shown,
                                         report=shown["report"], images=images))
    page.headers["Content-Disposition"] = f'attachment; filename="{file_name(test, "html")}"'
    return page


@app.route("/report/<name>/video", methods=["GET", "POST"])
def video_state(name):
    """POST starts making the video; GET says how it is going."""
    folder, test = saved_test(name)
    target = folder / f"video-{language()}.mp4"
    state = video.start(test, folder, language(), target) if request.method == "POST" else video.state(target)
    if state == "busy":
        return say(429, "Another video is being made. Please try again in a minute.")
    return jsonify(state=state)


@app.get("/report/<name>/video.mp4")
def video_file(name):
    folder, test = saved_test(name)
    target = folder / f"video-{language()}.mp4"
    if not target.exists():
        abort(404)
    return send_file(target, mimetype="video/mp4", as_attachment=True, download_name=file_name(test, "mp4"))


@app.get("/ask")
def chat_so_far():
    key = request.args.get("report")
    if not find_report(key):
        return say(404, "This report is no longer available. Run the test again to ask about it.")
    history = chats.get((request.remote_addr, key), [])
    return jsonify(history=history, left=ASK_LIMIT - len(history),
                   quick=[t(question, language()) for question in QUICK_QUESTIONS])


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
        question, reply = answer(test, history, choice.get("question"), language())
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
    if not re.fullmatch(r"example-[a-z-]+", folder):
        abort(404)
    return send_from_directory(RECORDINGS, f"{folder}/{step}.jpg")


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000)
