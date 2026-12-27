"""Notices when the blindfolded AI is going round in circles. This is plain code: the AI isn't asked.

One trip through the page is either passing every item that Tab can reach, in any order, or
going in a full circle back to the same item. The circle is for pages where some items can't
be reached, for example because a pop-up keeps the keyboard inside it.

The AI stands in for a determined visitor, who tries everything before giving up. After each
trip with nothing new tried, agent.py reminds it how many buttons and links are left. If it has
never tried anything at all, by pressing Enter or Space or by typing, the third trip ends the test.

It is stuck when it has tried every button and link it can reach, and then the same message has
stayed on the page for two trips and nothing new happened. Three things count as new, and start
the count again: an item not heard before, a change of message, and trying something for the
first time.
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
        self.everything = bool(reachable) and set(reachable) <= self.numbers()
        return circle or self.everything

    def numbers(self):
        return {item[0] for item in self.passed if item}


class StuckDetector:
    def __init__(self):
        self.stuck_on = None  # the message that was still showing when the AI got stuck
        self.tried = False  # has it pressed Enter or Space, or typed?
        self.explored = 0  # trips made before trying anything
        self.idle_trips = 0  # all trips made with nothing new tried
        self._pressable = {}  # number -> "button" or "link", for those Tab can reach now
        self._pressed = set()  # numbers of the buttons and links tried
        self._unnamed = set()
        self._circle = None  # all the keyboard can get to, when it goes round only part of the page
        self._known = set()  # everything heard and tried so far in this test
        self._message = ""
        self._item = None
        self._touring = None
        self._begin(None)

    def _begin(self, item):
        """Start counting again from this item."""
        self._trips, self._trip = 0, Trip(item)

    def untried(self):
        """(buttons and links it can reach but hasn't tried, how many of those have no name)"""
        left = set(self._pressable) - self._pressed
        if self._circle:
            left &= self._circle
        return len(left), len(left & self._unnamed)

    def hear(self, action, item, message, reachable=(), pressable=()):
        """Note one step: what was done, the item the keyboard is now on, and the message showing.

        An item is (number, how it sounds). reachable has the number of every item Tab can reach,
        and pressable has (number, "button" or "link") for each of those that is one.
        """
        before, self._item = self._item, item
        self.tried = self.tried or action not in EXPLORING
        # Enter works on buttons and links, and Space only on buttons.
        kind = self._pressable.get(before[0]) if before else None
        if kind and action == "pressed Enter" or kind == "button" and action == "pressed Space":
            self._pressed.add(before[0])
        self._pressable = dict(pressable)
        if item and item[1].endswith("NO NAME"):
            self._unnamed.add(item[0])
        if item not in self._known:
            self._circle = None  # the page has more to it than that
        first_try = action not in EXPLORING and (action, before) not in self._known
        self._tour(action, item, before, reachable, first_try)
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
            if self._trips >= TRIPS and not self.untried()[0]:
                self.stuck_on = message

    def _tour(self, action, item, before, reachable, first_try):
        """Count the trips with nothing new tried."""
        if item is None or first_try or not self._touring:
            self._touring = item and Trip(item)
        elif item != before and self._touring.finishes(action, item, reachable):
            self.idle_trips += 1
            self.explored += not self.tried
            self._circle = None if self._touring.everything else self._touring.numbers()
            self._touring = Trip(item)
