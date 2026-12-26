"""The keyboard-only visitor. Presses Tab through a page with plain code, no AI.

Run:  python keyboard.py                (checks pages/broken.html)
      python keyboard.py some/page.html

It checks that (a) every clickable item can be reached, (b) the item the
keyboard is on can be seen, (c) the keyboard never gets stuck in a loop, and
(d) the order follows the page from top to bottom. Each press of Tab is
reported as a step as soon as its result is known. It never presses Enter, so
nothing on the page is opened or sent. Not covered: items inside iframes or
shadow DOM, and clicks handled by a script further up the page.
"""
import asyncio
import math
import sys

from blindfold import FOCUSED
from checks import group_problems
from pictures import look_and_snap, snapshot
from safety import address_of, finish_first, is_ours, open_browser, open_page
from unseen import GROUP, REASONS, name_of, repair

MAX_TABS = 80
SHOWN_PER_KIND = 6  # problems that also get their own step in the split view
PAD = 4  # pixels around an item, where a focus outline is usually drawn
FRAME_PRESSES = 25  # Tab presses inside an embedded frame before we call it stuck

# Our example pages hide the request form until the blanket button is pressed.
# Tab alone never opens it, so it is shown first and its controls are checked too.
REVEAL = "() => document.querySelectorAll('[hidden]').forEach(el => { el.hidden = false; })"

# Every element we talk about gets a number, so Python can point back at it.
KEEP = """
  const od = window.__od ||= {ids: new WeakMap(), items: []};
  const keep = el => {
    if (!od.ids.has(el)) { od.ids.set(el, od.items.length); od.items.push(el); }
    return od.ids.get(el);
  };
  const clean = text => (text || '').replace(/\\s+/g, ' ').trim();
  const describe = el => {
    const parent = el.parentElement;
    const before = parent ? [...parent.childNodes].filter(n => n.nodeType === Node.TEXT_NODE)
      .map(n => clean(n.data)).find(Boolean) || '' : '';
    return {text: clean(el.innerText || el.textContent).slice(0, 60), before: before.slice(0, 60)};
  };
  const selector = el => {
    const part = e => e.id ? '#' + CSS.escape(e.id)
      : e.tagName.toLowerCase() + (e.classList[0] ? '.' + CSS.escape(e.classList[0]) : '');
    if (el.id || el.classList.length) return part(el);
    for (let up = el.parentElement; up && up !== document.body; up = up.parentElement)
      if (up.id || up.classList.length || ['HEADER', 'NAV', 'MAIN', 'FOOTER', 'ASIDE', 'FORM'].includes(up.tagName))
        return part(up) + ' ' + part(el);
    return part(el);
  };
"""

# Everything a person could click: real controls, and anything with a pointer cursor.
CLICKABLE = """() => {""" + KEEP + """
  const NATIVE = 'a[href], button, input:not([type=hidden]), select, textarea, summary, ' +
    '[contenteditable=""], [contenteditable=true], [tabindex]:not([tabindex^="-"]), [role=button], ' +
    '[role=link], [role=checkbox], [role=radio], [role=switch], [role=tab], [role=menuitem], ' +
    '[role=option], [role=slider], [role=combobox], [role=textbox]';
  const FOCUSABLE = 'a[href], button, input, select, textarea, summary, [tabindex], label';
  const found = [];
  for (const el of document.body.querySelectorAll('*')) {
    if (el.matches('svg *, script, style, template') || el.matches(':disabled') || el.closest('[inert]')) continue;
    const native = el.matches(NATIVE);
    // A pointer cursor is inherited, so only the outermost element counts.
    if (!native && (getComputedStyle(el).cursor !== 'pointer' || el.querySelector(FOCUSABLE) ||
        (el.parentElement && el.parentElement.closest(FOCUSABLE)))) continue;
    if (!el.checkVisibility({visibilityProperty: true, opacityProperty: true})) continue;
    const r = el.getBoundingClientRect();
    if (r.width < 1 || r.height < 1) continue;
    found.push({id: keep(el), native});
    if (found.length >= 400) break;
  }
  return found;
}"""

# Clickable items that Tab never reached. In radio groups, tabs and menus only
# one item is a Tab stop and the arrow keys reach the rest, so those are fine.
UNREACHED = """([reached, candidates]) => {
  const od = window.__od;
  const got = new Set(reached), visited = reached.map(i => od.items[i]);
  const COMPOSITE = '[role=tablist], [role=menu], [role=menubar], [role=listbox], [role=radiogroup], ' +
    '[role=toolbar], [role=grid], [role=tree], [role=treegrid]';
  return candidates.filter(i => {
    if (got.has(i)) return false;
    const el = od.items[i];
    if (visited.some(v => v.contains(el) || el.contains(v))) return false;
    if (el.type === 'radio' && visited.some(v => v.type === 'radio' && v.name === el.name && v.form === el.form))
      return false;
    const group = el.parentElement && el.parentElement.closest(COMPOSITE);
    return !(group && visited.some(v => group.contains(v)));
  });
}"""

FOCUSED_INFO = """function () {""" + KEEP + """
  const atTop = this === document.body || this === document.documentElement;
  const r = this.getBoundingClientRect();
  const tabindex = parseInt(this.getAttribute('tabindex'));
  const s = getComputedStyle(this);
  return {
    id: keep(this), atTop, frame: this.tagName === 'IFRAME', tabindex: isNaN(tabindex) ? null : tabindex,
    page: {left: r.left + scrollX, top: r.top + scrollY, right: r.right + scrollX, bottom: r.bottom + scrollY},
    ...describe(this), selector: selector(this),
    outline: s.outlineStyle === 'none' ? 'none' : `${s.outlineWidth} ${s.outlineStyle} ${s.outlineColor}`,
  };
}"""

ITEM = """([i, fix]) => {""" + KEEP + """
  const el = od.items[i];
  const r = el.getBoundingClientRect();
  const result = {rect: {left: r.left, top: r.top, right: r.right, bottom: r.bottom},
                  html: el.outerHTML, tag: el.tagName.toLowerCase(), ...describe(el), selector: selector(el)};
  if (fix === 'tabindex') {
    const copy = el.cloneNode(true);
    copy.removeAttribute('tabindex');
    result.fixed_html = copy.outerHTML;
  } else if (fix === 'reachable') {
    // Real buttons and links are reached by Tab and work with Enter, with no extra code.
    let copy = el.cloneNode(true);
    if (copy.getAttribute('tabindex') && parseInt(copy.getAttribute('tabindex')) < 0) {
      copy.removeAttribute('tabindex');
    } else if (['DIV', 'SPAN', 'P'].includes(copy.tagName)) {
      const button = document.createElement('button');
      button.setAttribute('type', 'button');
      for (const {name, value} of copy.attributes)
        if (!['role', 'tabindex'].includes(name)) button.setAttribute(name, value);
      button.append(...copy.childNodes);
      copy = button;
    } else {
      // Changing the tag of an li, td or img could break the page.
      copy.setAttribute('role', 'button');
      copy.setAttribute('tabindex', '0');
      copy.setAttribute('onkeydown',
        "if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); this.click(); }");
    }
    result.fixed_html = copy.outerHTML;
  }
  return result;
}"""

GROUPS = {
    "unreachable": {
        "title": ("1 clickable item can’t be reached with the keyboard",
                  "{n} clickable items can’t be reached with the keyboard"),
        "why": "Pressing Tab skips over them, so anyone who can’t use a mouse can’t choose them at all.",
        "how": "Use real buttons and links, which the keyboard reaches by itself. "
               "Never put tabindex=\"-1\" on something people need to click.",
    },
    "focus-loop": {
        "title": ("The keyboard gets stuck in a loop", "The keyboard gets stuck in a loop"),
        "why": "Pressing Tab keeps going round the same few items, so a keyboard user can never reach "
               "the rest of the page.",
        "how": "Let Tab move on through the whole page. Only keep the keyboard inside a pop-up while it "
               "is open, and let the Escape key close it.",
    },
    "unseen": GROUP,
    "focus-hidden": {
        "title": ("1 item shows no sign of the keyboard", "{n} items show no sign of the keyboard"),
        "why": "When the keyboard lands on them, nothing on the screen changes, so a sighted keyboard user "
               "can’t tell where they are.",
        "how": "Don’t remove the focus outline (outline: none). If you restyle it, keep it easy to see, "
               "for example a thick outline in a colour that stands out.",
    },
    "order": {
        "title": ("The order jumps around in 1 place", "The order jumps around in {n} places"),
        "why": "People expect Tab to move through the page in reading order, top to bottom. "
               "Jumps make them lose their place and miss things.",
        "how": "Put items in the page code in the order they appear on screen, and don’t use "
               "tabindex values above 0.",
    },
}


# What traps the keyboard is a script we can't see, so this shows the usual repair.
LOOP_FIX = """<!-- An example, because the cause is in the page's script.
     A real dialog keeps Tab inside only while it is open, and Escape closes it. -->
<dialog id="popup">
  …
  <button type="button" onclick="popup.close()">Close</button>
</dialog>
<script>popup.showModal();</script>"""


def clip_of(rect, window):
    """The screen area of an item and its outline, in whole pixels, or None if off screen."""
    left, top = max(0, math.floor(rect["left"] - PAD)), max(0, math.floor(rect["top"] - PAD))
    right = min(window["width"], math.ceil(rect["right"] + PAD))
    bottom = min(window["height"], math.ceil(rect["bottom"] + PAD))
    if right - left <= PAD * 2 or bottom - top <= PAD * 2:
        return None
    return {"x": left, "y": top, "width": right - left, "height": bottom - top}


def jumps_back(before, after):
    """Does Tab go backwards, against reading order, from one box to the next?"""
    if after["bottom"] <= before["top"]:  # the next item is higher up the page
        return after["left"] < before["right"]  # moving up into a column on the right is fine
    overlap = min(before["bottom"], after["bottom"]) - max(before["top"], after["top"])
    same_line = overlap > 0.5 * min(before["bottom"] - before["top"], after["bottom"] - after["top"])
    return same_line and after["right"] <= before["left"]


class KeyboardTest:
    def __init__(self, page, chrome, on_step, pace=0):
        self.page, self.chrome, self.on_step = page, chrome, on_step
        self.window = page.viewport_size
        self.steps, self.problems, self.order = [], [], []
        self.waiting = None  # the last item, until we know if its focus could be seen
        self.pace, self.last_step = pace, 0.0  # seconds between steps, so people watching can follow
        self.stopping = False

    async def item(self, i, fix=None):
        return await self.page.evaluate(ITEM, [i, fix])

    async def element(self, i):
        return await self.page.evaluate_handle("i => window.__od.items[i]", i)

    async def step(self, text, problem=False, picture=None, box=None, unseen=None):
        clock = asyncio.get_running_loop().time
        if self.pace and not self.stopping:
            await asyncio.sleep(max(0, self.last_step + self.pace - clock()))
        self.last_step = clock()
        step = {"action": "", "text": text, "box": box, "problem": problem, **({"unseen": unseen} if unseen else {})}
        self.steps.append(step)
        if self.on_step:
            self.on_step(step, picture)

    def problem(self, kind, sentence, step, item=None):
        item = item or {}
        self.problems.append({"kind": kind, "problem": sentence, "step": step, "selector": item.get("selector"),
                              "html": item.get("html"), "fixed_html": item.get("fixed_html")})

    async def settle(self):
        """Wait for any smooth scrolling to stop."""
        await self.page.wait_for_timeout(60)
        last = None
        for _ in range(10):
            now = await self.page.evaluate("[scrollX, scrollY]")
            if now == last:
                return
            last = now
            await self.page.wait_for_timeout(50)

    async def focused(self):
        """The item the keyboard is on, using the same view Chrome gives screen readers."""
        found = await self.chrome.send("Runtime.evaluate", {"expression": FOCUSED})
        target = {"objectId": found["result"]["objectId"]}
        reply = await self.chrome.send(
            "Runtime.callFunctionOn", {**target, "functionDeclaration": FOCUSED_INFO, "returnByValue": True})
        info = reply["result"]["value"]
        if not info["atTop"]:
            try:
                tree = await self.chrome.send("Accessibility.getPartialAXTree", {**target, "fetchRelatives": False})
                info["name"] = name_of(tree["nodes"][0])
            except Exception:
                info["name"] = name_of(None)
        return info

    async def hold(self, info, number, jump):
        """Keep the item's picture until the next Tab shows how it looks without focus."""
        item = await self.item(info["id"])
        clip = clip_of(item["rect"], self.window)
        focused = await self.page.screenshot(clip=clip, animations="disabled") if clip else None
        element = await self.element(info["id"])
        picture, box, unseen = await look_and_snap(self.page, element)
        info["unseen"] = unseen
        html, fixed_html = await repair(self.page, element) if unseen else (None, None)
        self.waiting = {**info, "number": number, "clip": clip, "focused": focused, "picture": picture, "box": box,
                        "jump": None if unseen else jump, "repair": {"html": html, "fixed_html": fixed_html}}

    async def let_go(self, compare=True):
        """The keyboard has left the item: compare how it looks now, then add its step."""
        held, self.waiting = self.waiting, None
        parts, problems = [f"Tab → {held['name']}"], []
        if held["unseen"]:
            parts.append("Nothing to see there ✗")
            problems.append(("unseen", f"The keyboard lands on the {held['name']}, but you can’t see it: "
                                       f"{REASONS[held['unseen']]}.", {"selector": held["selector"], **held["repair"]}))
        elif compare:
            item = await self.item(held["id"])
            clip = clip_of(item["rect"], self.window)
            # Only the same area at the same size can be compared fairly.
            if clip and held["clip"] and (clip["width"], clip["height"]) == (held["clip"]["width"], held["clip"]["height"]):
                unfocused = await self.page.screenshot(clip=clip, animations="disabled")
                if unfocused == held["focused"]:
                    parts.append("Focus not visible ✗")
                    problems.append(("focus-hidden", f"Nothing on the screen changes when the keyboard is "
                                                     f"on the {held['name']}.", focus_fix(held)))
                else:
                    parts.append("Focus visible ✓")
            else:
                parts.append("Focus visible: couldn’t compare, because the item moved")
        if held["jump"]:
            problems.append(held["jump"])
        for kind, sentence, item in problems:
            self.problem(kind, sentence, len(self.steps) + 1, item)
        text = ". ".join(parts)
        if problems:
            text += "." + "".join(f" Problem: {sentence}" for _, sentence, _ in problems)
        await self.step(text, bool(problems), held["picture"], held["box"], held["unseen"])

    async def jump(self, info):
        """Did Tab just jump backwards from the previous item?"""
        seen = [item for item in self.order if not item.get("unseen")]  # hidden items have no place on the page
        if not seen or not jumps_back(seen[-1]["page"], info["page"]):
            return None
        before = seen[-1]
        sentence = f"After the {before['name']}, Tab jumps back up the page to the {info['name']}."
        # A tabindex above 0 is the usual cause, so point at it.
        culprit = next((x for x in (before, info) if (x["tabindex"] or 0) > 0), None)
        if culprit:
            sentence += f" The {culprit['name']} has tabindex=\"{culprit['tabindex']}\", " \
                        f"which pulls it out of the normal order."
            return "order", sentence, await self.item(culprit["id"], "tabindex")
        # In the page's code this item comes later than the one below it on the screen.
        first, second = await self.item(before["id"]), await self.item(info["id"])
        return "order", sentence, {"selector": second["selector"], "html": f"{first['html']}\n…\n{second['html']}",
                                   "fixed_html": f"{second['html']}\n…\n{first['html']}"}

    async def walk(self):
        """Press Tab until the keyboard goes round the page, gets stuck, or we reach our limit."""
        seen, presses, in_frame = {}, 0, 0
        while presses < MAX_TABS:
            if self.stopping:
                break
            await self.page.keyboard.press("Tab")
            presses += 1
            await self.settle()
            info = await self.focused()
            moved = not self.order or info["atTop"] or info["id"] != self.order[-1]["id"]
            if self.waiting and moved:
                await self.let_go()
            if info["atTop"]:
                return "round", presses
            if not moved:
                in_frame += 1
                if info["frame"] and in_frame < FRAME_PRESSES:
                    continue  # moving between items inside an embedded frame
                if self.waiting:
                    await self.let_go(compare=False)
                return "stuck", presses
            in_frame = 0
            if info["id"] in seen:
                return ("round" if info["id"] == self.order[0]["id"] else "loop"), presses
            seen[info["id"]] = len(self.order)
            await self.hold(info, presses, await self.jump(info))
            self.order.append(info)
        if self.waiting:
            await self.let_go()
        return ("stopped" if self.stopping else "limit"), presses

    async def run(self):
        candidates = await self.page.evaluate(CLICKABLE)
        # A pointer cursor alone does not make something clickable: check for a click handler.
        clickable = [c["id"] for c in candidates if c["native"]]
        for c in [c for c in candidates if not c["native"]][:150]:
            handle = await self.chrome.send("Runtime.evaluate", {"expression": f"window.__od.items[{c['id']}]"})
            found = await self.chrome.send("DOMDebugger.getEventListeners", {"objectId": handle["result"]["objectId"]})
            if {"click", "mousedown", "mouseup", "pointerdown", "pointerup"} & {x["type"] for x in found["listeners"]}:
                clickable.append(c["id"])

        picture, box = await snapshot(self.page)
        await self.step(f"Opened the page and found {len(clickable)} thing{'' if len(clickable) == 1 else 's'} "
                        f"that can be clicked. Now pressing Tab, with no mouse.", picture=picture, box=box)
        ending, presses = await self.walk()
        reached = [info["id"] for info in self.order]

        if ending == "round":
            picture, box = await snapshot(self.page)
            await self.step(f"Tab → back to the top of the page. The keyboard went round the whole page "
                            f"in {presses} press{'' if presses == 1 else 'es'}.", picture=picture, box=box)
            missed = await self.page.evaluate(UNREACHED, [reached, clickable])
            for count, i in enumerate(missed):
                item = await self.item(i, "reachable")
                what = f"“{item['text']}”" if item["text"] else f"A {item['tag']} with no name"
                if item["before"] and item["before"] != item["text"]:
                    what += f" (under “{item['before']}”)"
                sentence = f"{what} can be clicked, but Tab never reaches it."
                self.problem("unreachable", sentence, len(self.steps) + 1, item)
                if count < SHOWN_PER_KIND:
                    picture, box, unseen = await look_and_snap(self.page, await self.element(i), scroll=True)
                    await self.step(f"Never reached: {sentence}", True, picture, box, unseen)
        elif ending in ("loop", "stuck"):
            info = await self.focused()
            if ending == "stuck":
                sentence = f"Pressing Tab on the {info['name']} does nothing: the keyboard stays there."
            else:
                first = self.order[[i["id"] for i in self.order].index(info["id"])]
                count = len(self.order) - self.order.index(first)
                sentence = (f"After the {self.order[-1]['name']}, Tab goes back to the {info['name']} and keeps going round "
                            f"the same {count} items, so the rest of the page can’t be reached.")
            item = await self.item(info["id"])
            self.problem("focus-loop", sentence, len(self.steps) + 1, {**item, "fixed_html": LOOP_FIX})
            picture, box, unseen = await look_and_snap(self.page, await self.element(info["id"]))
            await self.step(f"Tab → {info['name']} again. Problem: {sentence}", True, picture, box, unseen)
        elif ending == "limit":
            await self.step(f"Stopped after {MAX_TABS} presses, our limit. The rest of the page was not checked.")
        return ending, presses, len(set(reached) | set(clickable))


def focus_fix(info):
    """The outline the browser draws on the item now, and one that is easy to see."""
    rule = f"{info['selector']}:focus-visible {{\n  outline: %s;\n}}"
    return {"selector": info["selector"], "html": rule % info["outline"],
            "fixed_html": rule % "3px solid #1a5fb4;\n  outline-offset: 2px"}


async def check_keyboard(page_path, real_site=False, on_step=None, pace=0):
    """Test one page. Returns everything the results screen needs.

    on_step(step, picture) is called after every step, at most once every pace seconds.
    """
    async with open_browser(real_site) as context:
        page = await open_page(context, address_of(page_path))
        if is_ours(page_path):
            await page.evaluate(REVEAL)
        test = KeyboardTest(page, await context.new_cdp_session(page), on_step, pace)
        # Stopping lets the current press finish, as Playwright hangs if interrupted.
        ending, presses, total = await finish_first(test.run(), on_cancel=lambda: setattr(test, "stopping", True))

    groups = group_problems(test.problems, GROUPS)
    reached = len(test.order)
    story = f"Open Door pressed Tab {presses} time{'' if presses == 1 else 's'}"
    story += {
        "round": f" and went round the whole page. It reached {reached} of the {total} clickable items it found.",
        "loop": f", then stopped because the keyboard was going round in a loop. It reached {reached} items.",
        "stuck": f", then stopped because the keyboard could not move on. It reached {reached} items.",
        "limit": f" and reached {reached} items, then stopped at our limit.",
        "stopped": f" and reached {reached} items before the test was stopped.",
    }[ending]
    if not test.problems:
        story += " Every one showed clearly where the keyboard was, in an order that follows the page."
    problem_steps = [p["step"] for p in test.problems]
    key_step = min(problem_steps) if problem_steps else len(test.steps)
    checked_by = ("Checked by code, with no AI: after every press of Tab, Open Door compared a picture of the "
                  "item with and without the keyboard on it.")
    if is_ours(page_path):
        checked_by += " The hidden request form was opened first, so its controls were checked too."
    return {
        "done": not test.problems,
        "ended": {"limit": "steps", "loop": "stuck", "stuck": "stuck"}.get(ending, "finished"),
        "story": story,
        "checked_by": checked_by,
        "key_step": key_step,
        "key_step_is_alert": bool(problem_steps),
        "groups": groups,
        "steps": test.steps,
    }


def print_step(step, picture):
    print(("  ! " if step["problem"] else "    ") + step["text"])


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    report = asyncio.run(check_keyboard(sys.argv[1] if len(sys.argv) > 1 else "pages/broken.html",
                                        on_step=print_step))
    print("\nRESULT:", "NO PROBLEMS" if report["done"] else "PROBLEMS FOUND")
    print(report["story"])
    for group in report["groups"]:
        print(f"\n{group['title']}")
        for item in group["items"]:
            print("  -", item["problem"])
