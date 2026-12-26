"""Makes a small MP4 of a saved test: one slide for each step, with its words as captions.

Chrome draws the slides, because it joins Hindi letters correctly and wraps long lines.
ffmpeg then shows each slide for as long as it takes to read.
"""
import asyncio
import base64
import shutil
import subprocess
import tempfile
import threading
from html import escape
from pathlib import Path

from reports import present
from safety import open_browser
from words import t

SIZE = {"width": 960, "height": 770}  # a 960 by 600 picture with the caption below
MOST_WORDS = 520  # letters in one caption
FFMPEG_SECONDS = 180

STYLE = """
body { margin: 0; width: 960px; height: 770px; overflow: hidden; background: #2b2230; color: white;
       font-family: "Segoe UI", "Noto Sans", "Nirmala UI", "Noto Sans Devanagari", system-ui, sans-serif; }
.shot { position: relative; width: 960px; height: 600px; overflow: hidden; background: #ece3d5; }
.shot img { display: block; width: 100%; height: 100%; }
.outline { position: absolute; border-radius: 3px; box-shadow: 0 0 0 2px white, 0 0 0 5px #ff1f8f, 0 0 0 7px #2b2230; }
.caption { height: 170px; box-sizing: border-box; padding: 12px 22px; line-height: 1.4; overflow: hidden;
           border-left: 10px solid #d99a2b; overflow-wrap: anywhere; }
.problem .caption { border-color: #ff8a9a; background: #4a1a25; }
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


def slides(test, folder, lang):
    """(HTML, seconds) for each slide."""
    shown = present(test, lang)
    report, steps = shown["report"], shown["steps"]
    yield (f'<div class="card"><p>Open Door · {escape(shown["who"])}</p><h1>{escape(shown["title"])}</h1>'
           f'<p>{escape(shown["task"])}</p><p>{escape(shown.get("recorded_on", ""))}</p></div>'), 3.5
    picture = ""
    for number, step in enumerate(steps, 1):
        file = folder / f"{number}.jpg"
        if step["picture"] and file.exists():
            image = base64.b64encode(file.read_bytes()).decode()
            picture = f'<img src="data:image/jpeg;base64,{image}" alt="">'
        box = step["box"] if step["picture"] else None
        outline = "" if not box else (
            f'<div class="outline" style="left:{box["left"] * 100:.2f}%;top:{box["top"] * 100:.2f}%;'
            f'width:{box["width"] * 100:.2f}%;height:{box["height"] * 100:.2f}%"></div>')
        line = step["line"] if len(step["line"]) <= MOST_WORDS else step["line"][:MOST_WORDS - 1] + "…"
        size = 23 if len(line) <= 240 else 19 if len(line) <= 360 else 16
        yield (f'<div class="{"problem" if step["problem"] else ""}"><div class="shot">{picture}{outline}</div>'
               f'<div class="caption" style="font-size:{size}px"><b>'
               f'{escape(t("Step {n} of {m}", lang, n=number, m=len(steps)))}:</b> {escape(line)}</div></div>',
               min(8, 1.4 + len(line) / 22))
    listed = "".join(f"<li>{escape(group['title'])}</li>" for group in report["groups"][:6])
    yield (f'<div class="card {"done" if report["done"] else ""}"><p>Open Door · {escape(t("Result", lang))}</p>'
           f'<h1>{escape(report["verdict"])}</h1><p>{escape(report["problems_title"])}</p><ul>{listed}</ul></div>'), 6


async def draw(test, folder, lang, work):
    """Save each slide as a picture, and return ffmpeg's list of them."""
    lines, last = [], None
    async with open_browser(viewport=SIZE) as context:
        page = await context.new_page()
        for number, (body, seconds) in enumerate(slides(test, folder, lang)):
            await page.set_content(f'<!DOCTYPE html><html lang="{lang}"><style>{STYLE}</style><body>{body}</body></html>')
            last = f"file '{number:03}.jpg'"
            (work / f"{number:03}.jpg").write_bytes(await page.screenshot(type="jpeg", quality=88))
            lines += [last, f"duration {seconds:.2f}"]
    return "\n".join([*lines, last, ""])  # ffmpeg ignores the last duration unless the file is repeated


def make_video(test, folder, lang, target):
    with tempfile.TemporaryDirectory(prefix="open-door-video-", ignore_cleanup_errors=True) as place:
        work = Path(place)
        (work / "slides.txt").write_text(asyncio.run(draw(test, folder, lang, work)), encoding="utf-8")
        subprocess.run(
            [ffmpeg_path(), "-nostdin", "-loglevel", "error", "-y", "-f", "concat", "-i", "slides.txt",
             "-vf", "fps=5,scale=out_range=tv,format=yuv420p", "-c:v", "libx264", "-preset", "veryfast", "-tune", "stillimage",
             "-crf", "28", "-threads", "1", "-movflags", "+faststart", "video.mp4"],
            cwd=work, check=True, timeout=FFMPEG_SECONDS, capture_output=True)
        if (folder / "owner.json").exists():  # not deleted while the video was being made
            new = target.with_suffix(".new")
            shutil.copyfile(work / "video.mp4", new)
            new.replace(target)


_one_at_a_time = threading.Lock()
_jobs = {}  # the video being made or the last ones that failed: file -> "making" or "failed"


def state(target):
    return "ready" if target.exists() else _jobs.get(target, "none")


def start(test, folder, lang, target):
    """Start making a video, unless it is ready or being made. Returns its state, or "busy"."""
    if state(target) in ("ready", "making"):
        return state(target)
    if not _one_at_a_time.acquire(blocking=False):
        return "busy"
    _jobs.clear()
    _jobs[target] = "making"

    def work():
        try:
            make_video(test, folder, lang, target)
            _jobs.pop(target, None)
        except Exception as error:
            print("Video not made:", type(error).__name__, "-", getattr(error, "stderr", None) or error)
            _jobs[target] = "failed"
        finally:
            _one_at_a_time.release()

    threading.Thread(target=work, daemon=True).start()
    return "making"
