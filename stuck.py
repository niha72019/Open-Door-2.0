"""Notices when the blindfolded AI is going round in circles.

It is stuck when the same message has stayed on the page while the keyboard went through
the whole page twice and nothing new happened. This is plain code: the AI isn't asked.

One trip through the page is either passing every item that Tab can reach, in any order, or
going in a full circle back to the same item. The circle is for pages where some items can't
be reached, for example because a pop-up keeps the keyboard inside it.

Three things count as new, and start the count again: an item not heard before, a change
of message, and trying something for the first time, such as pressing Enter on a button.
"""
TRIPS = 2
MOVES = {"pressed Tab": 1, "pressed Shift+Tab": -1}


class StuckDetector:
    def __init__(self):
        self.stuck_on = None  # the message that was still showing when the AI got stuck
        self._known = set()  # everything heard and tried so far in this test
        self._message = ""
        self._item = None
        self._begin(None)

    def _begin(self, item):
        """Start counting again from this item."""
        self._trips = 0
        self._start_trip(item)

    def _start_trip(self, item):
        self._start, self._moved, self._passed = item, 0, {item}

    def hear(self, action, item, message, reachable=()):
        """Note one step: what was done, the item the keyboard is now on, and the message showing.

        An item is (number, how it sounds). reachable has the number of every item Tab can reach.
        """
        before, self._item = self._item, item
        news = {item}
        if action not in MOVES:
            news.add((action, before))
        is_new = not news <= self._known or message != self._message
        self._known |= news
        self._message = message
        if is_new or not message or item is None:
            self._begin(item)
        elif item == before:
            pass  # the keyboard didn't move, or it is moving inside an embedded frame
        elif action not in MOVES:
            self._start_trip(item)
        else:
            # Tab counts forwards and Shift+Tab backwards, so going to and fro is not a circle.
            self._moved += MOVES[action]
            self._passed.add(item)
            circle = item == self._start and abs(self._moved) >= len(self._passed)
            everything = bool(reachable) and set(reachable) <= {number for number, _ in self._passed}
            if circle or everything:
                self._trips += 1
                self._start_trip(item)
                if self._trips >= TRIPS:
                    self.stuck_on = message
