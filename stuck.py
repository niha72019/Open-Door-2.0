"""Notices when the blindfolded AI is going round in circles. This is plain code: the AI isn't asked.

One trip through the page is either passing every item that Tab can reach, in any order, or
going in a full circle back to the same item. The circle is for pages where some items can't
be reached, for example because a pop-up keeps the keyboard inside it.

Until the AI tries something, by pressing Enter or Space or by typing, its trips are counted as
exploring. agent.py reminds it to start after the first and second trips, and ends the test
after the third.

Once it has tried something, it is stuck when the same message has stayed on the page for two
trips and nothing new happened. Three things count as new, and start the count again: an item
not heard before, a change of message, and trying something for the first time.
"""
TRIPS = 2
MOVES = {"pressed Tab": 1, "pressed Shift+Tab": -1}
EXPLORING = {*MOVES, "pressed ArrowDown", "pressed ArrowUp"}


class Trip:
    """One trip through the page, from the item where it starts."""

    def __init__(self, start):
        self.start, self.moved, self.passed = start, 0, {start}

    def finishes(self, action, item, reachable):
        """Note a move to an item, and say whether that completes the trip."""
        # Tab counts forwards and Shift+Tab backwards, so going to and fro is not a circle.
        self.moved += MOVES.get(action, 0)
        self.passed.add(item)
        circle = item == self.start and abs(self.moved) >= len(self.passed)
        everything = bool(reachable) and set(reachable) <= {number for number, _ in self.passed}
        return circle or everything


class StuckDetector:
    def __init__(self):
        self.stuck_on = None  # the message that was still showing when the AI got stuck
        self.tried = False  # has it pressed Enter or Space, or typed?
        self.explored = 0  # trips made before trying anything
        self._known = set()  # everything heard and tried so far in this test
        self._message = ""
        self._item = None
        self._exploring = None
        self._begin(None)

    def _begin(self, item):
        """Start counting again from this item."""
        self._trips, self._trip = 0, Trip(item)

    def hear(self, action, item, message, reachable=()):
        """Note one step: what was done, the item the keyboard is now on, and the message showing.

        An item is (number, how it sounds). reachable has the number of every item Tab can reach.
        """
        before, self._item = self._item, item
        self.tried = self.tried or action not in EXPLORING
        if not self.tried:
            self._explore(action, item, before, reachable)
        news = {item}
        if action not in MOVES:
            news.add((action, before))
        is_new = not news <= self._known or message != self._message
        self._known |= news
        self._message = message
        if is_new or not message or item is None or not self.tried:
            self._begin(item)
        elif item == before:
            pass  # the keyboard didn't move, or it is moving inside an embedded frame
        elif action not in MOVES:
            self._trip = Trip(item)
        elif self._trip.finishes(action, item, reachable):
            self._trips += 1
            self._trip = Trip(item)
            if self._trips >= TRIPS:
                self.stuck_on = message

    def _explore(self, action, item, before, reachable):
        if item is None or item == before:
            return
        if not self._exploring:
            self._exploring = Trip(item)
        elif self._exploring.finishes(action, item, reachable):
            self.explored += 1
            self._exploring = Trip(item)
