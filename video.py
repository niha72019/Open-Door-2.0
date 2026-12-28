"""Makes a small MP4 of a saved test: one slide for each step, with its words as captions.

Chrome draws the slides, because it wraps long lines well. eSpeak NG reads each one aloud, like
a screen reader. ffmpeg then shows each slide for as long as it takes to read and to hear.
"""
import asyncio
import base64
import math
import shutil
import subprocess
import tempfile
import threading
from html import escape
from pathlib import Path

from reports import present
from safety import open_browser
from voice import VoiceError, find_espeak, join, speak

SIZE = {"width": 960, "height": 770}  # a 960 by 600 picture with the caption below
MOST_WORDS = 520  # letters in one caption
FFMPEG_SECONDS = 180
FRAMES = 5  # a second
PAUSE = 0.6  # seconds of quiet after each slide is read aloud
WITH_VOICE, SILENT = "video-voice.mp4", "video-silent.mp4"

STYLE = """
body { margin: 0; width: 960px; height: 770px; overflow: hidden; background: #2b2230; color: white;
       font-family: "Segoe UI", "Noto Sans", system-ui, sans-serif; }
.shot { position: relative; width: 960px; height: 600px; overflow: hidden; background: #ece3d5; }
.shot img { display: block; width: 100%; height: 100%; }
.outline { position: absolute; border-radius: 3px; box-shadow: 0 0 0 2px white, 0 0 0 5px #ff1f8f, 0 0 0 7px #2b2230; }
.caption { height: 170px; box-sizing: border-box; padding: 12px 22px; line-height: 1.4; overflow: hidden;
           border-left: 10px solid #d99a2b; overflow-wrap: anywhere; }
.problem .caption { border-color: #ff8a9a; background: #4a1a25; }
.note { position: absolute; inset: auto 0 0; margin: 0; padding: 10px 18px; background: #2b2230; font-size: 20px; }
.caption b { color: #f6d695; }
.card { height: 770px; box-sizing: border-box; padding: 70px 80px; border-top: 16px solid #d99a2b; background: #6f1f2b; }
.done.card { background: #23594c; }
h1 { margin: 0 0 24px; font-size: 44px; line-height: 1.3; overflow-wrap: anywhere; }
.card p, .card li { font-size: 25px; line-height: 1.5; overflow-wrap: anywhere; }
"""


def ffmpeg_path():
    found = shutil.which("ffmpeg")
    if found:
        return found
    import imageio_ffmpeg  # brings its own ffmpeg, for computers without one
    return imageio_ffmpeg.get_ffmpeg_exe()


def slides(test, folder):
    """(HTML, words to read aloud, seconds needed to read it) for each slide."""
    shown = present(test)
    report, steps, ending = shown["report"], shown["steps"], shown["ending"]
    yield (f'<div class="card"><p>Open Door · {escape(shown["who"])}</p><h1>{escape(shown["title"])}</h1>'
           f'<p>{escape(shown["task"])}</p><p>{escape(shown.get("recorded_on", ""))}</p></div>',
           f"Open Door. {shown['who']} test. {shown['title']}. {shown['task']}.", 3.5)
    picture = ""
    for number, step in enumerate(steps, 1):
        file = folder / f"{number}.jpg"
        if step["picture"] and file.exists():
            image = base64.b64encode(file.read_bytes()).decode()
            picture = f'<img src="data:image/jpeg;base64,{image}" alt="">'
        box = step["box"] if step["picture"] else None
        mark = "" if not box else (
            f'<div class="outline" style="left:{box["left"] * 100:.2f}%;top:{box["top"] * 100:.2f}%;'
            f'width:{box["width"] * 100:.2f}%;height:{box["height"] * 100:.2f}%"></div>')
        if step["note"]:
            mark = f'<p class="note">{escape(step["note"])}</p>'
        line = step["line"] if len(step["line"]) <= MOST_WORDS else step["line"][:MOST_WORDS - 1] + "…"
        size = 23 if len(line) <= 240 else 19 if len(line) <= 360 else 16
        yield (f'<div class="{"problem" if step["problem"] else ""}"><div class="shot">{picture}{mark}</div>'
               f'<div class="caption" style="font-size:{size}px"><b>Step {number} of {len(steps)}:</b> '
               f'{escape(line)}</div></div>',
               f"Step {number}. {line}", min(8, 1.4 + len(line) / 22))
    titles = [group["title"] for group in report["groups"][:6]]
    listed = "".join(f"<li>{escape(title)}</li>" for title in titles)
    story = report["story"] if ending.get("small") else ""
    note = f'<p>{escape(story)}</p><p style="font-size:19px">{escape(ending["title"])}.</p>' if story else (
        f'<p>{escape(ending["title"])}</p>')
    yield (f'<div class="card {"done" if report["done"] else ""}"{' style="padding-top:36px"' if story else ''}><p>Open Door · Result</p>'
           f'<h1>{escape(report["verdict"])}</h1>{note}'
           f'<p>{escape(report["problems_title"])}</p><ul>{listed}</ul></div>',
           ". ".join([f"Result: {report['verdict']}", *([story.rstrip(".")] if story else []), ending["title"], report["problems_title"], *titles]) + ".", max(6, len(story) / 18))


async def draw(test, folder, work, spoken):
    """Save each slide as a picture, and its words as sound if spoken. Returns [(sound file, seconds)]."""
    parts = []
    async with open_browser(viewport=SIZE) as context:
        page = await context.new_page()
        for number, (body, words, seconds) in enumerate(slides(test, folder)):
            await page.set_content(f'<!DOCTYPE html><html lang="en"><style>{STYLE}</style><body>{body}</body></html>')
            (work / f"{number:03}.jpg").write_bytes(await page.screenshot(type="jpeg", quality=88))
            sound = work / f"{number:03}.wav"
            if spoken:
                seconds = max(seconds, await asyncio.to_thread(speak, words, sound) + PAUSE)
            # Whole frames, so the voice and the pictures can't drift apart.
            parts.append((sound, math.ceil(seconds * FRAMES) / FRAMES))
    return parts


def make_video(test, folder, spoken):
    """Make the video and return whether it has a voice."""
    with tempfile.TemporaryDirectory(prefix="open-door-video-", ignore_cleanup_errors=True) as place:
        work = Path(place)
        try:
            parts = asyncio.run(draw(test, folder, work, spoken))
            if spoken:
                join(parts, work / "voice.wav")
        except VoiceError as error:  # a silent video is better than none
            print("Video voice failed:", error)
            spoken = False
            parts = asyncio.run(draw(test, folder, work, False))
        lines = [f"file '{sound.stem}.jpg'\nduration {seconds:.2f}" for sound, seconds in parts]
        # ffmpeg ignores the last duration unless the file is repeated.
        (work / "slides.txt").write_text("\n".join([*lines, f"file '{parts[-1][0].stem}.jpg'", ""]), encoding="utf-8")
        total = sum(seconds for _, seconds in parts)
        sound = ["-i", "voice.wav"] if spoken else []
        encode = ["-c:a", "aac", "-b:a", "64k", "-ac", "1"] if spoken else []
        subprocess.run(
            [ffmpeg_path(), "-nostdin", "-loglevel", "error", "-y", "-f", "concat", "-i", "slides.txt", *sound,
             "-vf", f"fps={FRAMES},scale=out_range=tv,format=yuv420p", "-c:v", "libx264", "-preset", "veryfast",
             "-tune", "stillimage", "-crf", "28", "-threads", "1", *encode, "-t", f"{total:.2f}",
             "-movflags", "+faststart", "video.mp4"],
            cwd=work, check=True, timeout=FFMPEG_SECONDS, capture_output=True)
        if (folder / "owner.json").exists():  # not deleted while the video was being made
            target = folder / (WITH_VOICE if spoken else SILENT)
            new = target.with_suffix(".new")
            shutil.copyfile(work / "video.mp4", new)
            new.replace(target)
    return spoken


_one_at_a_time = threading.Lock()
_jobs = {}  # the video being made, or the last one that failed: folder -> "making" or "failed"
_voice_failed = set()  # folders whose video is silent although eSpeak NG is installed


def best(folder):
    """The video file to download, or None. One with a voice wins."""
    return next((folder / name for name in (WITH_VOICE, SILENT) if (folder / name).exists()), None)


def why_silent(folder):
    """What to tell people about a video without a voice, or None if it has one."""
    if best(folder) == folder / WITH_VOICE:
        return None
    if folder in _voice_failed:
        return "It has no voice this time, because eSpeak NG couldn’t read the steps aloud."
    return "It has no voice, because eSpeak NG isn’t installed on this server. The README says how to add it."


def state(folder):
    # A silent video is made again if eSpeak NG has been installed since.
    ready = best(folder) and (not why_silent(folder) or folder in _voice_failed or not find_espeak())
    return _jobs.get(folder) or ("ready" if ready else "none")


def start(test, folder):
    """Start making a video, unless it is ready or being made. Returns its state, or "busy"."""
    if state(folder) in ("ready", "making"):
        return state(folder)
    if not _one_at_a_time.acquire(blocking=False):
        return "busy"
    _jobs.clear()
    _jobs[folder] = "making"

    def work():
        try:
            spoken = bool(find_espeak())
            if not make_video(test, folder, spoken) and spoken:
                _voice_failed.add(folder)
            _jobs.pop(folder, None)
        except Exception as error:
            print("Video not made:", type(error).__name__, "-", getattr(error, "stderr", None) or error)
            _jobs[folder] = "failed"
        finally:
            _one_at_a_time.release()

    threading.Thread(target=work, daemon=True).start()
    return "making"
