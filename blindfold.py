"""A browser you can only hear.

It opens a page, presses keys, and reports roughly what a screen reader
would say. Screenshots are for people watching and are never given to the AI.
"""
from pictures import look_and_snap
from safety import address_of, finish_first, open_browser, open_page
from stuck import StuckDetector
from unseen import REASONS, name_of, repair

ALLOWED_KEYS = ["Tab", "Shift+Tab", "Enter", "Space", "ArrowDown", "ArrowUp"]
SUCCESS_TEXT = "Request received"
TEXT_BOXES = ("textbox", "searchbox", "combobox")
FORM_BLOCKED = "This form was not sent, because Open Door only tests pages and never sends real forms."

# Chrome's internal names for things -> the words a person would hear
SPOKEN = {"textbox": "text box", "RootWebArea": "top of page", "generic": "item", "Iframe": "frame"}

FOCUSED = """(() => {
  let el = document.activeElement || document.body;
  while (el.shadowRoot && el.shadowRoot.activeElement) el = el.shadowRoot.activeElement;
  return el;
})()"""

DESCRIBE = """function () {
  const visible = selector => [...document.querySelectorAll(selector)]
    .filter(el => el.checkVisibility()).map(el => el.innerText.trim()).filter(Boolean).join(' ').slice(0, 300);
  const atTop = this === document.body || this === document.documentElement;
  const formBlocked = !!window.__formBlocked;
  window.__formBlocked = false;
  // Two items can sound the same, so each gets a number, never used again on the next page.
  // reachable: the number of every item Tab can go to. pressable: which of them are buttons and links.
  const BUTTONS = 'button, summary, input[type=button], input[type=submit], input[type=reset], input[type=image], [role=button]';
  const LINKS = 'a[href], area[href], [role=link]';
  const known = window.__odNumbers ||= {of: new WeakMap(), next: Math.floor(Math.random() * 1e12)};
  const number = el => known.of.get(el) || (known.of.set(el, known.next), known.next++);
  const canReach = el => {
    if (el.tabIndex < 0 || el.matches(':disabled') || el.closest('[inert]')) return false;
    if (!el.checkVisibility({visibilityProperty: true})) return false;
    if (el.type !== 'radio' || !el.name) return true;
    const group = [...el.getRootNode().querySelectorAll('input[type=radio]')]  // Tab stops once in each group
      .filter(other => other.name === el.name && other.form === el.form);
    return el === (group.find(other => other.checked) || group[0]);
  };
  const within = root => [...root.querySelectorAll('*')]
    .flatMap(el => [...(canReach(el) ? [el] : []), ...(el.shadowRoot ? within(el.shadowRoot) : [])]);
  const reachable = within(document);
  return {
    atTop, formBlocked, number: number(this), reachable: reachable.map(number),
    pressable: reachable.filter(el => el.matches(BUTTONS + ',' + LINKS))
      .map(el => [number(el), el.matches(BUTTONS) ? 'button' : 'link']),
    title: document.title,
    alert: visible('[role=alert]'),
    status: visible('[role=status]'),
  };
}"""


class BlindfoldedBrowser:
    def __init__(self, page_path, show=False, on_step=None, real_site=False):
        self.address = address_of(page_path)
        self.real_site = real_site
        self.show = show
        self.on_step = on_step
        self.log = []
        self.unseen = []  # problems: items the keyboard was on that can't be seen
        self.circling = StuckDetector()
        self._name = ""
        self._item = None  # which item the keyboard is on, and how it sounds
        self._reachable = self._pressable = ()
        self._last_messages = ""
        self._last_alert = ""
        self._new_tabs = []
        self._loading = False

    async def __aenter__(self):
        self._opened = open_browser(self.real_site, self.show)
        context = await self._opened.__aenter__()
        try:
            await self._use(await open_page(context, self.address))
            context.on("page", lambda page: self._new_tabs.append(page))
        except BaseException as error:
            await self._opened.__aexit__(type(error), error, error.__traceback__)
            raise
        return self

    async def __aexit__(self, *error):
        await self._opened.__aexit__(None, None, None)

    async def _use(self, page):
        self.page = page
        self._chrome = await page.context.new_cdp_session(page)

        def watch(request, loading):
            if request.is_navigation_request() and request.frame == page.main_frame:
                self._loading = loading

        page.on("request", lambda request: watch(request, True))
        page.on("requestfailed", lambda request: watch(request, False))
        page.on("domcontentloaded", lambda _: setattr(self, "_loading", False))

    async def press(self, key):
        if key not in ALLOWED_KEYS:
            return f"Not allowed. Use one of: {', '.join(ALLOWED_KEYS)}"
        return await finish_first(self._press(key))

    async def type(self, text):
        return await finish_first(self._type(text))

    async def _press(self, key):
        await self.page.keyboard.press(key)
        return await self._record(f"pressed {key}", may_navigate=key in ("Enter", "Space"))

    async def _type(self, text):
        await self.page.keyboard.type(text)
        return await self._record(f"typed '{text}'")

    async def succeeded(self):
        """Check the example page itself, so we never rely on the AI's word."""
        return SUCCESS_TEXT in await self.page.locator("#success").inner_text()

    async def _record(self, action, may_navigate=False):
        await self._settle(may_navigate)
        step = {"action": action, **await self._listen()}
        self.circling.hear(action, self._item, self._last_messages, self._reachable, self._pressable)
        picture = await self._look(step)
        self.log.append(step)
        if self.on_step:
            self.on_step(step, picture)
        return step["heard"]

    async def _look(self, step):
        """Take a picture for people watching, and note where the item is or why it can't be seen."""
        try:
            element = await self.page.evaluate_handle(FOCUSED)
        except Exception:
            element = None  # the page is changing
        picture, step["box"], unseen = await look_and_snap(self.page, element)
        if unseen:
            step["unseen"] = unseen
            before, after = await repair(self.page, element)
            if before not in [problem["html"] for problem in self.unseen]:
                self.unseen.append({
                    "kind": "unseen", "name": self._name, "html": before, "fixed_html": after,
                    "problem": f"In step {len(self.log) + 1}, the keyboard landed on the {self._name}, but nobody can "
                               f"see it: {REASONS[unseen]}."})
        return picture

    async def _settle(self, may_navigate):
        if not self.real_site:
            await self.page.wait_for_timeout(50)
            return
        await self.page.wait_for_timeout(700 if may_navigate else 150)
        if self._new_tabs:
            await self._use(self._new_tabs.pop())
            self._new_tabs.clear()
            self._loading = False
            try:
                await self.page.wait_for_load_state("domcontentloaded", timeout=10000)
            except Exception:
                pass
        for _ in range(40):
            if not self._loading:
                break
            await self.page.wait_for_timeout(250)

    async def _listen(self):
        for _ in range(3):
            try:
                return await self._describe_focus()
            except Exception:  # the page changed while we were listening
                await self.page.wait_for_timeout(700)
        self._item = None
        return {"heard": "The page is still loading.", "alert": False, "landmark": "a loading page"}

    async def _describe_focus(self):
        # Ask Chrome for the accessibility info of the focused item.
        # This is the same information Chrome hands to real screen readers.
        focused = await self._chrome.send("Runtime.evaluate", {"expression": FOCUSED})
        target = {"objectId": focused["result"]["objectId"]}
        tree = await self._chrome.send("Accessibility.getPartialAXTree", {**target, "fetchRelatives": False})
        reply = await self._chrome.send(
            "Runtime.callFunctionOn", {**target, "functionDeclaration": DESCRIBE, "returnByValue": True}
        )
        page = reply["result"]["value"]
        node = tree["nodes"][0]
        self._name = name_of(node)
        role = node.get("role", {}).get("value", "item")
        name = " ".join(node.get("name", {}).get("value", "").split())[:160]
        value = str(node.get("value", {}).get("value", "")).strip()[:160]

        landmark = None  # a reason to stop and think when moving quickly
        if page["atTop"]:
            heard = f"Top of page. {page['title']}"
            landmark = "the top of the page"
        else:
            if role in TEXT_BOXES:
                landmark = "a text box"
            heard = f"{SPOKEN.get(role, role)}, {name or 'NO NAME'}"
            if value:
                heard += f", contains '{value}'"

        self._item = (page["number"], heard)
        self._reachable, self._pressable = page["reachable"], page["pressable"]

        # Alerts and status messages are read aloud when they change.
        messages = " ".join(filter(None, [page["alert"], page["status"]]))
        if messages and messages != self._last_messages:
            heard += f". Message: {messages}"
            landmark = "a message"
        if page["formBlocked"]:
            heard += f". Message: {FORM_BLOCKED}"
            landmark = "a message"
        new_alert = bool(page["alert"]) and page["alert"] != self._last_alert
        self._last_messages, self._last_alert = messages, page["alert"]
        return {"heard": heard, "alert": new_alert, "landmark": landmark}
