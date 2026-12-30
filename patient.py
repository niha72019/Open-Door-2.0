"""Keeps an AI test going when Gemini hangs, is too busy or drops the connection.

Each request gets 15 seconds. If it fails, it is sent again after a wait of 2, then 4, then
8 seconds, so a service in trouble gets more and more room to recover. If that doesn't help,
the fallback model takes over for the rest of the test.
"""
import asyncio
import time
from contextlib import contextmanager

import httpx
from strands.models import Model
from strands.types.exceptions import ContextWindowOverflowException, ModelNetworkException, ModelThrottledException

REQUEST_SECONDS = 15
BACKOFF = (2, 4, 8)  # seconds to wait before each retry


def codes_of(error):
    """The HTTP codes of an error and of the errors that led to it."""
    codes = set()
    while error:
        codes.add(getattr(error, "code", None))
        error = error.__cause__ or error.__context__
    return codes - {None}


def what_helps(error):
    """"retry", "switch" to the other model, or None if neither would help."""
    codes = codes_of(error)
    if isinstance(error, ContextWindowOverflowException):
        return None
    if 404 in codes:  # there is no such model
        return "switch"
    passing = (asyncio.TimeoutError, httpx.TransportError, ModelThrottledException, ModelNetworkException)
    if isinstance(error, passing) or codes & {408, 429, 500, 502, 503, 504}:
        return "retry"
    return None


class PatientModel(Model):
    """The first model, with retries, and then the next one. Made anew for each test.

    models is a list of (name, model). pause() books a turn and gives the seconds to wait for it,
    so retries keep the same distance between requests as everything else.
    """

    def __init__(self, models, pause=lambda: 0):
        self.models, self.pause = models, pause
        self.using = 0
        self.on_switch = None  # called when the next model takes over
        self.on_wait = None  # called with True when a request starts, and False when its answer is here
        # Where the time went, in seconds: keeping our distance between requests, answers that
        # came, requests that failed or hung, and the waits before sending those again.
        self.spent = dict.fromkeys(["pauses", "answers", "failed", "backoff"], 0.0)
        self.answers = self.failures = 0

    @property
    def name(self):
        return self.models[self.using][0]

    def update_config(self, **config):
        self.models[self.using][1].update_config(**config)

    def get_config(self):
        return self.models[self.using][1].get_config()

    async def structured_output(self, *args, **kwargs):
        async for event in self.models[self.using][1].structured_output(*args, **kwargs):
            yield event

    async def stream(self, *args, **kwargs):
        # The whole answer is collected first, so that half an answer is never used.
        for event in await self._answer(args, kwargs):
            yield event

    @contextmanager
    def _timed(self, kind):
        begun = time.monotonic()
        try:
            yield
        finally:  # also when the test ends in the middle of it
            self.spent[kind] += time.monotonic() - begun

    async def _answer(self, args, kwargs):
        if self.on_wait:
            self.on_wait(True)
        try:
            return await self._from_any_model(args, kwargs)
        finally:
            if self.on_wait:
                self.on_wait(False)

    async def _from_any_model(self, args, kwargs):
        while True:
            try:
                return await self._with_retries(args, kwargs)
            except Exception as error:
                if not what_helps(error) or self.using + 1 >= len(self.models):
                    raise
                failed = self.name
                self.using += 1
                print(f"{failed} isn't answering, so {self.name} takes over.")
                if self.on_switch:
                    self.on_switch()

    async def _with_retries(self, args, kwargs):
        model = self.models[self.using][1]

        async def collect():
            return [event async for event in model.stream(*args, **kwargs)]

        for wait in (*BACKOFF, None):
            with self._timed("pauses"):
                await asyncio.sleep(self.pause())
            begun, kind = time.monotonic(), "failed"
            try:
                events = await asyncio.wait_for(collect(), REQUEST_SECONDS)
                kind = "answers"
                self.answers += 1
                return events
            except Exception as error:
                self.failures += 1
                if wait is None or what_helps(error) != "retry":
                    raise
                print(f"{self.name}: {type(error).__name__}. Trying again in {wait} seconds.")
            finally:
                self.spent[kind] += time.monotonic() - begun
            with self._timed("backoff"):
                await asyncio.sleep(wait)
