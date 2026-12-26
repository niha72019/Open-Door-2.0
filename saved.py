"""Tests that visitors chose to save.

Each one gets a folder named by 128 random bits, which is also its link, so links can't be
guessed. Whoever saved it also gets a separate delete key. Only a fingerprint of that key is
kept here, so nobody can learn the key from the server's files.
"""
import hashlib
import hmac
import json
import re
import secrets
import shutil
import time
from datetime import datetime, timedelta
from pathlib import Path

SAVED = Path(__file__).parent / "recordings" / "saved"
KEEP_DAYS = 30
MOST_SAVED = 500  # so saved tests can't fill the disk
KEPT = ("site", "persona", "limit", "title", "task", "real_site", "steps", "report")
_last_sweep = 0.0


class SaveFull(Exception):
    """There is no room for another saved test."""


def fingerprint(key):
    return hashlib.sha256(key.encode()).hexdigest()


def day(moment):
    return f"{moment.day} {moment:%B %Y}"


def folder_of(name):
    """The folder of a saved test that still exists and hasn't expired, or None."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{22}", str(name or "")):
        return None
    folder = SAVED / name
    try:
        owner = json.loads((folder / "owner.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if time.time() >= owner["expires"]:
        remove(folder)
        return None
    return folder


def save(test, pictures, goal):
    """Write a finished test to disk. Returns its name, its delete key and its last day."""
    sweep(force=True)
    SAVED.mkdir(parents=True, exist_ok=True)
    if sum(1 for _ in SAVED.iterdir()) >= MOST_SAVED:
        raise SaveFull
    now = datetime.now()
    name, key = secrets.token_urlsafe(16), secrets.token_urlsafe(24)
    expires = now + timedelta(days=KEEP_DAYS)
    details = {**{part: test[part] for part in KEPT}, "goal": goal, "recorded_on": day(now),
               "expires_on": day(expires)}
    new = SAVED / f".new-{name}"
    try:
        new.mkdir()
        for number, picture in list(pictures.items()):
            (new / f"{number}.jpg").write_bytes(picture)
        (new / "test.json").write_text(json.dumps(details, ensure_ascii=False, indent=1), encoding="utf-8")
        (new / "owner.json").write_text(json.dumps({"delete_key": fingerprint(key), "expires": expires.timestamp()}),
                                        encoding="utf-8")
        new.rename(SAVED / name)  # last, so a link never leads to half a test
    except OSError:
        shutil.rmtree(new, ignore_errors=True)
        raise
    return name, key, details["expires_on"]


def load(name):
    folder = folder_of(name)
    if not folder:
        return None
    try:
        return json.loads((folder / "test.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def delete(name, key):
    """Delete a saved test if the key is right. Returns whether it was."""
    folder = folder_of(name)
    if not folder:
        return False
    owner = json.loads((folder / "owner.json").read_text(encoding="utf-8"))
    if not hmac.compare_digest(owner["delete_key"], fingerprint(str(key or ""))):
        return False
    remove(folder)
    return True


def remove(folder):
    # Without owner.json the link stops working at once, even if a picture is still in use.
    (folder / "owner.json").unlink(missing_ok=True)
    shutil.rmtree(folder, ignore_errors=True)


def sweep(force=False):
    """Delete expired tests and leftovers, at most once an hour."""
    global _last_sweep
    if not force and time.time() - _last_sweep < 3600:
        return
    _last_sweep = time.time()
    for folder in SAVED.glob("*") if SAVED.exists() else []:
        try:
            if (folder / "owner.json").exists():
                folder_of(folder.name)
            elif time.time() - folder.stat().st_mtime > 3600:
                shutil.rmtree(folder, ignore_errors=True)
        except (OSError, ValueError, KeyError) as error:
            print("Saved test not checked:", type(error).__name__)
