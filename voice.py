"""Reads text aloud with eSpeak NG, a small free program that works without the internet.

It sounds like a classic screen reader. Without it, videos are made silent.
"""
import os
import re
import shutil
import subprocess
import wave
from pathlib import Path

VOICE = "en-gb"
WORDS_A_MINUTE = 180
SPEAK_SECONDS = 30
WINDOWS_PLACES = [Path(os.getenv(name) or "C:/Program Files") / "eSpeak NG" / "espeak-ng.exe"
                  for name in ("ProgramFiles", "ProgramFiles(x86)")]


class VoiceError(Exception):
    """eSpeak NG is there but couldn't read the text."""


def find_espeak():
    """Where eSpeak NG is, or None. The Windows installer doesn't add it to PATH."""
    return shutil.which("espeak-ng") or next((str(place) for place in WINDOWS_PLACES if place.exists()), None)


def sayable(text):
    """The text without the signs that only make sense on a screen."""
    text = text.replace("NO NAME", "no name").replace("→", ",").replace("…", ".")
    text = re.sub(r"[✓✗“”\"]", " ", text)
    text = re.sub(r"\[\[|\]\]", " ", text)  # eSpeak would read these as its own sound codes
    text = re.sub(r"[\x00-\x1f\x7f\s]+", " ", text)
    return re.sub(r"\s+([,.:;])", r"\1", text).strip()


def speak(text, file):
    """Save the text, read aloud, as a WAV file. Returns its length in seconds."""
    # The text goes in as a file, never as part of the command, because it can come from any website.
    words = file.with_suffix(".txt")
    words.write_text(sayable(text) or ".", encoding="utf-8")
    try:
        subprocess.run([find_espeak(), "-v", VOICE, "-s", str(WORDS_A_MINUTE), "-b", "1", "-f", words.name, "-w", file.name],
                       cwd=file.parent, check=True, timeout=SPEAK_SECONDS, capture_output=True, stdin=subprocess.DEVNULL)
        with wave.open(str(file)) as sound:
            return sound.getnframes() / sound.getframerate()
    except (OSError, TypeError, subprocess.SubprocessError, wave.Error, EOFError, ZeroDivisionError) as error:
        raise VoiceError(f"{type(error).__name__}: {getattr(error, 'stderr', None) or error}") from error


def join(parts, target):
    """One WAV file from (file, seconds) pairs, with silence after each so it lasts exactly that long."""
    with wave.open(str(target), "wb") as whole:
        total = written = 0
        for number, (file, seconds) in enumerate(parts):
            with wave.open(str(file)) as sound:
                if not number:
                    whole.setparams(sound.getparams())
                rate, width = sound.getframerate(), sound.getsampwidth() * sound.getnchannels()
                total += seconds
                room = round(total * rate) - written  # counted from the start, so small errors can't add up
                frames = sound.readframes(min(room, sound.getnframes()))
            whole.writeframes(frames + bytes(room * width - len(frames)))
            written += room
