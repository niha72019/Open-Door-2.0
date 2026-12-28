"""Fixes accessibility problems in HTML files with rules only. No AI.

Run:  python fix_files.py SITE_FOLDER OUTPUT_FILE "demo-site/**/*.html"

SITE_FOLDER is only read: apart from a marked copy of the page being checked, which is
deleted again, nothing in it changes. The fixed pages and a report, for conversation.py,
go into OUTPUT_FILE. The checks run again on each fixed page, and a page that got worse
is left as it was.

The website uses the same rules for a page that someone pasted, through fix_pasted(). That
page is never put in a file: it opens in the locked-down browser that tested it.
"""
import asyncio
import json
import re
import subprocess
import sys
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path

from check_files import VISITORS, check_file, code_block, count_of, matching_files, plain, problems_in
from checks import find_problems
from clues import guess
from keyboard import REVEAL, check_keyboard
from low_vision import LOOK, VIEWS, contrast, hex_of, needed, open_view, ratio_text, suggest
from safety import PastedPage, address_of, open_browser, open_page
from source import MARK, Source, apply, attribute, change_tag, without_marks

GUESSED = "Guessed: please check"
LONGEST_BODY = 55_000  # GitHub allows 65,536 characters
MOST_FIXES = 400  # for one page, so a huge page can't take for ever
LISTED = 50  # lines in each list of the comment
PASTED_SECONDS = 240  # the longest a pasted page may take
RENAME = {"div", "span", "p", "a", "b", "i", "em", "strong", "section", "article"}  # can simply become a button
WRAP = {"li", "td", "th", "dt", "dd", "h1", "h2", "h3", "h4", "h5", "h6", "figure", "figcaption"}  # get one inside

# These rules have no weight at all, so the page's own styles for the item still win.
BUTTON_CSS = """:where([data-open-door~="button"]) {
  margin: 0; padding: 0; border: 0; background: none; color: inherit;
  font: inherit; text-align: inherit; cursor: pointer;
}"""
BLOCK_CSS = """:where([data-open-door~="block"]) { display: block; width: 100%; box-sizing: border-box; }"""

WHY = {
    "button": "It only worked with a mouse, so people using a keyboard or screen reader couldn’t choose it.",
    "tabindex": "It pulled the keyboard out of the page’s normal order, so people lost their place.",
    "unreachable": "tabindex=\"-1\" made the Tab key skip it, so keyboard users couldn’t choose it.",
    "label": "A screen reader said only what kind of box it was, not what to put in it.",
    "name": "A screen reader said only what kind of item it was, not what it does.",
    "image": "A screen reader couldn’t say what the picture shows.",
    "focus": "Nothing on the screen showed when the keyboard was on it.",
    "contrast": "The text was too faint for people with low vision.",
}

# Everything that needs a name, with the clues to one. {i} is the place in window.__named.
SCAN = r"""mark => {
  const clean = text => (text || '').replace(/\s+/g, ' ').trim();
  const number = el => el.hasAttribute(mark) ? +el.getAttribute(mark) : null;
  const CONTROL = 'button, a[href], [role=button], [role=link], input[type=button], input[type=submit], ' +
    'input[type=reset], input[type=image]';
  const BOX = 'textarea, select, [role=textbox], input:not([type=hidden], [type=button], [type=submit], ' +
    '[type=reset], [type=image])';
  window.__named = [...document.querySelectorAll(`${CONTROL}, ${BOX}, img`)].slice(0, 1500);
  return window.__named.map(el => {
    const inside = [el, ...el.querySelectorAll('*')];
    const pictures = inside.filter(e => e.matches('img, input[type=image]'));
    const first = (list, read) => list.map(read).find(Boolean) || '';
    const owner = el.matches('img') ? el.closest(CONTROL) : null;
    return {
      mark: number(el), tag: el.tagName.toLowerCase(),
      kind: el.matches('img') ? 'image' : el.matches(BOX) ? 'box' : el.matches('a, [role=link]') ? 'link' : 'button',
      after: el.matches('[type=checkbox], [type=radio]'),
      noAlt: el.matches('img') && !el.hasAttribute('alt') && !el.matches('[aria-label], [aria-labelledby], [role=presentation], [role=none]'),
      owner: owner && number(owner), ownerText: owner ? clean(owner.textContent) : '',
      tiny: el.matches('img') && el.complete && el.naturalWidth > 0 && el.naturalWidth <= 2,
      id: el.id, uniqueId: !!el.id && document.querySelectorAll('#' + CSS.escape(el.id)).length === 1,
      name: el.matches(BOX) ? el.getAttribute('name') || '' : '',
      text: clean(el.textContent).slice(0, 80),
      svgTitle: first([...el.querySelectorAll('svg title')], e => clean(e.textContent)),
      title: first(inside, e => clean(e.getAttribute('title'))),
      classes: inside.flatMap(e => [...e.classList]).slice(0, 60),
      src: first(pictures, e => e.getAttribute('src')),
    };
  });
}"""

SHAPE = r"""([mark, marks]) => marks.map(n => {
  const el = document.querySelector(`[${mark}="${n}"]`);
  if (!el) return null;
  const s = getComputedStyle(el), space = el.parentElement.getBoundingClientRect().width;
  return {block: s.display === 'block' && s.float === 'none' && s.position === 'static' &&
                 el.getBoundingClientRect().width > space * 0.6};
})"""

# Which elements a rule would also reach, and which piece of the source each one is.
REACH = r"""([mark, items]) => items.map(item => {
  const el = window.__lv.items[item.id];
  let all = [];
  try { all = [...document.querySelectorAll(item.selector)]; } catch {}
  return {mark: el.hasAttribute(mark) ? +el.getAttribute(mark) : null,
          same: all.map(e => window.__lv.ids.has(e) ? window.__lv.ids.get(e) : -1)};
})"""


class Page:
    """One HTML page while it is being fixed. A page with no path was pasted by a visitor."""

    def __init__(self, text, path=None):
        self.original = self.text = text
        self.path, self.real_site = path, path is None
        self.fixes, self.css, self.leave, self.before = [], {}, set(), None

    @asynccontextmanager
    async def marked(self):
        """The page so far, in a file next to the original so its styles and pictures still load."""
        source = Source(self.full_text())
        with self.copy(source.marked()) as copy:
            yield source, copy

    @contextmanager
    def copy(self, text):
        """What the checks need to open this version of the page."""
        if not self.path:
            yield PastedPage(text)
            return
        copy = self.path.with_name(f".open-door-{self.path.stem}.html")
        with open(copy, "w", encoding="utf-8", newline="") as file:
            file.write(text)
        try:
            yield str(copy)
        finally:
            copy.unlink()

    @asynccontextmanager
    async def browser(self, copy):
        """A tab with the page open, with the parts of our own files that start hidden showing."""
        async with open_browser(self.real_site, bypass_csp=self.real_site) as context:
            tab = await open_page(context, address_of(copy))
            if self.path:
                await tab.evaluate(REVEAL)
            yield tab, await context.new_cdp_session(tab)

    def full_text(self):
        """The page with our styles added at the end of its head."""
        if not self.css:
            return self.text
        newline = "\r\n" if "\r\n" in self.text else "\n"
        rules = "\n".join(self.css.values())
        block = f'<style data-open-door="fixes">\n/* Added by Open Door */\n{rules}\n</style>\n'.replace("\n", newline)
        ends = {tag.name: tag.close for tag in reversed(Source(self.text).tags) if tag.close is not None}
        place = ends.get("head", ends.get("body", len(self.text)))
        return self.text[:place] + block + self.text[place:]


class Edits:
    """The changes of one round. Several fixes can change the same start tag."""

    def __init__(self, page, source):
        self.page, self.source, self.tags, self.other = page, source, {}, []

    def fix(self, kind, what, tag, changes=None, rename=None, other=(), **more):
        """Note one fix, with its own before and after."""
        if len(self.page.fixes) >= MOST_FIXES:
            return
        changes, other = changes or {}, list(other)
        if rename:
            other.append((tag.close, tag.close_end, f"</{rename}>"))
        now = self.tags.setdefault(tag, ({}, []))
        now[0].update(changes)
        now[1].extend([rename] if rename else [])
        self.other += other
        start = min([tag.start] + [edit[0] for edit in other])
        end = max([self.source.range_of(tag)[1]] + [edit[1] for edit in other])
        text = self.source.text
        edits = other + [(tag.start, tag.end, change_tag(self.source.start_tag(tag), changes, rename))]
        after = apply(text[start:end], [(a - start, b - start, new) for a, b, new in edits])
        self.page.fixes.append({"kind": kind, "what": what, "before": text[start:end], "after": after, **more})

    def save(self):
        edits = self.other + [(tag.start, tag.end, change_tag(self.source.start_tag(tag), changes, (names or [None])[0]))
                              for tag, (changes, names) in self.tags.items()]
        self.page.text = apply(self.source.text, edits)


def mark_of(html):
    """The source number in the item's own start tag, or None if a script made the item."""
    found = re.match(r"<(?:\"[^\"]*\"|'[^']*'|[^>\"'])*>", html or "")
    mark = attribute(found[0], MARK) if found else None
    return int(mark[2]) if mark and mark[2].isdigit() else None


def short(text, limit=60):
    text = " ".join((text or "").split())
    return text[:limit - 1] + "…" if len(text) > limit else text


# ---- Round 1: things the keyboard can't use properly ----

async def fix_controls(page):
    async with page.marked() as (source, copy):
        page.before = page.before or await check_file(copy, page.real_site)
        found = [item for _, group, item in problems_in(page.before) if group["kind"] in ("mouse-only", "unreachable")]
        marks = list(dict.fromkeys(mark for mark in (mark_of(item["html"]) for item in found) if mark is not None))
        async with page.browser(copy) as (tab, _):
            shapes = dict(zip(marks, await tab.evaluate(SHAPE, [MARK, marks])))

    edits = Edits(page, source)
    for mark in marks:
        tag, shape = source.tags[mark], shapes[mark]
        text = source.start_tag(tag)
        start, end = source.range_of(tag)
        words = short(re.sub(r"<[^>]*>", " ", source.text[start:end]))
        what = f"“{words}” is now a real button" if words else f"A clickable {tag.name} is now a real button"
        tabindex = attribute(text, "tabindex")
        if mark in page.leave or not shape:
            continue
        if tag.name in ("button", "input", "select", "textarea") or tag.name == "a" and attribute(text, "href"):
            if tabindex:
                edits.fix("unreachable", f"The Tab key now reaches the {tag.name} “{words}”" if words
                          else f"The Tab key now reaches a {tag.name}", tag, {"tabindex": None})
        elif tag.close is None and tag.name != "img":
            continue  # its end can't be found safely
        elif tag.name in RENAME:
            changes = {"type": "button", "tabindex": None,
                       "data-open-door": "button block" if shape["block"] else "button"}
            role = attribute(text, "role")
            if role and role[2] in ("button", "link"):
                changes["role"] = None
            edits.fix("button", what, tag, changes, "button", made=mark)
            page.css["button"] = BUTTON_CSS
            if shape["block"]:
                page.css["block"] = BLOCK_CSS
        elif tag.name in WRAP:
            # Clicking the button inside also counts as a click on the item around it.
            edits.fix("button", what, tag, {"tabindex": None} if tabindex else {}, other=[
                (tag.end, tag.end, '<button type="button" data-open-door="button block">'),
                (tag.close, tag.close, "</button>")])
            page.css.update(button=BUTTON_CSS, block=BLOCK_CSS)
        elif tag.name == "img":
            edits.fix("button", "A clickable picture is now inside a real button", tag, {}, other=[
                (tag.start, tag.start, '<button type="button" data-open-door="button" '
                                       'onclick="if (event.target === this) this.firstElementChild.click()">'),
                (tag.end, tag.end, "</button>")])
            page.css["button"] = BUTTON_CSS

    for mark, tag in enumerate(source.tags):
        value = attribute(source.start_tag(tag), "tabindex")
        if value and re.fullmatch(r"\+?0*[1-9]\d*", value[2].strip()) and mark not in marks:
            by_itself = tag.name in ("button", "input", "select", "textarea", "summary", "iframe") or (
                tag.name == "a" and attribute(source.start_tag(tag), "href"))
            edits.fix("tabindex", f"Removed tabindex=\"{value[2]}\" from a {tag.name}" if by_itself else
                      f"Changed tabindex=\"{value[2]}\" to 0 on a {tag.name}, so Tab still reaches it",
                      tag, {"tabindex": None if by_itself else "0"})
    return edits


async def lost_clicks(page):
    """Scripts can look for a “div.choice” that is now a button. True if any new button stopped working."""
    async with page.marked() as (_, copy), page.browser(copy) as (tab, chrome):
        count = await tab.evaluate("() => (window.__made = [...document.querySelectorAll("
                                   "'button[data-open-door]')]).length")
        for i in range(count):
            for place in (f"window.__made[{i}]", f"window.__made[{i}].parentElement"):
                handle = await chrome.send("Runtime.evaluate", {"expression": place})
                heard = await chrome.send("DOMDebugger.getEventListeners", {"objectId": handle["result"]["objectId"]})
                if {"click", "mousedown", "mouseup", "pointerdown", "pointerup"} & {x["type"] for x in heard["listeners"]}:
                    break
            else:
                return True
    return False


# ---- Round 2: names ----

def label_text(source, tag, after=False):
    """What sits next to a box: ("text", start, end, sure) or ("tag", tag, sure), or None.

    sure is False when it is one step further away, such as in the table cell before.
    """
    tokens = [token for token in source.tokens]
    place = next(i for i, token in enumerate(tokens) if token[0] == "start" and token[1] is tag)
    near = tokens[place + 1:] if after else tokens[place - 1::-1] if place else []
    outside, sure = ("end", True) if after else ("start", True)
    for kind, found, start, end in near:
        if kind == "text":
            words = source.text[start:end]
            if not words.strip():
                continue
            left = start + len(words) - len(words.lstrip())
            return ("text", left, start + len(words.rstrip()), sure) if re.search(r"\w", words) else None
        if found and found.name in ("br", "wbr"):
            continue
        if kind == outside:  # the edge of the box's own parent
            if not sure or not found or found.name not in ("td", "th", "div", "span", "p", "dd"):
                return None
            sure = False
            continue
        if not found or found.close is None or found.name not in (
                "label", "span", "div", "p", "b", "strong", "em", "td", "th", "dt", "h2", "h3", "h4", "h5", "h6", "legend"):
            return None
        inside = source.text[found.end:found.close]
        if re.search(r"<(a|button|input|select|textarea)\b", inside, re.IGNORECASE):
            return None
        return ("tag", found, sure) if re.search(r"\w", re.sub("<[^>]*>", "", inside)) else None
    return None


async def fix_names(page):
    async with page.marked() as (source, copy), page.browser(copy) as (tab, chrome):
        items = await tab.evaluate(SCAN, MARK)
        for i, item in enumerate(items):
            handle = await chrome.send("Runtime.evaluate", {"expression": f"window.__named[{i}]"})
            tree = await chrome.send("Accessibility.getPartialAXTree",
                                     {"objectId": handle["result"]["objectId"], "fetchRelatives": False})
            node = tree["nodes"][0]
            item["heard"] = "" if node.get("ignored") else node.get("name", {}).get("value", "").strip()
            item["ignored"] = bool(node.get("ignored"))

    edits, used = Edits(page, source), set(re.findall(r"""\bid\s*=\s*["']?([^\s"'>]+)""", source.text))
    labelled, named = set(), set()

    def new_id(wanted):
        n, wanted = 1, re.sub(r"[^a-z0-9]+", "-", wanted.lower()).strip("-")[:30] or "box"
        while (name := wanted if n == 1 else f"{wanted}-{n}") in used:
            n += 1
        used.add(name)
        return name

    for item in items:
        if item["mark"] is None or item["ignored"] and item["kind"] != "image":
            continue
        tag, kind = source.tags[item["mark"]], item["kind"]
        if kind == "image":
            if not item["noAlt"]:
                continue
            if item["tiny"] or item["owner"] is not None and (item["ownerText"] or item["owner"] in named):
                edits.fix("image", "A picture that adds nothing new is now skipped by screen readers", tag, {"alt": ""})
                continue
        elif kind == "box":
            if item["heard"]:
                continue
            place = label_text(source, tag, item["after"])
            if place and place[:2] not in labelled:
                words = source.text[place[1]:place[2]] if place[0] == "text" else re.sub(
                    "<[^>]*>", " ", source.text[place[1].end:place[1].close])
                what = f"The box next to “{short(words)}” is now connected to those words"
                changes, sure = {}, {} if place[-1] else {"guess": short(words), "clue": "the words nearest to it"}
                box_id = item["id"] if item["uniqueId"] else None
                labelled.add(place[:2])
                if place[0] == "text" or place[1].name == "label":
                    if not box_id:
                        box_id = changes["id"] = new_id(words)
                    if place[0] == "text":
                        other = [(place[1], place[1], f'<label for="{box_id}">'), (place[2], place[2], "</label>")]
                    else:
                        start = source.start_tag(place[1])
                        other = [(place[1].start, place[1].end, change_tag(start, {"for": box_id}))]
                else:
                    has = attribute(source.start_tag(place[1]), "id")
                    changes["aria-labelledby"] = has[2] if has else new_id(words + " label")
                    other = [] if has else [(place[1].start, place[1].end, change_tag(
                        source.start_tag(place[1]), {"id": changes["aria-labelledby"]}))]
                edits.fix("label", what, tag, changes, other=other, **sure)
                continue
        elif item["heard"]:
            # An emoji on its own is read out by its official name, such as “cross mark”.
            if re.search(r"\w", item["heard"]) or not guess({"text": item["heard"]})[0]:
                continue

        name, clue = guess(item)
        noun = {"box": "box", "image": "image"}.get(kind, kind)
        placeholder = None if name else f"TODO: describe this {noun}"
        what = f"Named a {noun} “{name or placeholder}”" if noun != "image" else \
            f"Described an image as “{name or placeholder}”"
        more = {"guess": name, "clue": clue} if name else {"todo": placeholder}
        attr = "alt" if item["tag"] in ("img",) else "aria-label"
        edits.fix("label" if kind == "box" else "image" if kind == "image" else "name", what, tag,
                  {attr: name or placeholder}, **more)
        named.add(item["mark"])
    return edits


# ---- Round 3: styles ----

async def fix_styles(page, strong):
    """Add rules for hidden focus and faint text. strong is the second try, for styles that beat ours."""
    important = " !important" if strong else ""
    changed = False
    async with page.marked() as (source, copy):
        report = await check_keyboard(copy, page.real_site)
        for item in [item for group in report["groups"] if group["kind"] == "focus-hidden" for item in group["items"]]:
            selector, key = item["selector"], f"focus {item['selector']}"
            # Blue with a white edge can be seen on both pale and dark backgrounds.
            rule = (f"{selector}:focus-visible {{\n  outline: 3px solid #1a5fb4{important};\n  outline-offset: 2px{important};\n"
                    f"  box-shadow: 0 0 0 7px #fff{important};\n}}")
            if page.css.get(key) != rule:
                page.css[key], changed = rule, True
                note(page, key, "focus", f"A clear outline now shows when the keyboard is on {selector}", item["html"], rule)

        inline = {}
        for view in VIEWS:
            async with open_view(copy, page.real_site, view) as tab:
                seen = (await tab.evaluate(LOOK, "contrast"))["contrast"]
                faint = [item for item in seen if contrast(item["ink"], item["background"])
                         < needed(item["size"], item["weight"])]
                if not faint:
                    continue
                reach = await tab.evaluate(REACH, [MARK, faint])
                by_id = {item["id"]: item for item in faint}
                for item, where in zip(faint, reach):
                    group = [by_id.get(i) for i in where["same"]]
                    shared = bool(group) and all(group)
                    colour = common_colour(group if shared else [item])
                    if not colour and shared:
                        shared, colour = False, common_colour([item])
                    if not colour:
                        continue
                    need, was = needed(item["size"], item["weight"]), contrast(item["ink"], item["background"])
                    now = ratio_text(contrast(colour, item["background"]), need)
                    before = f"{item['selector']} {{\n  color: {hex_of(item['ink'])};  /* {ratio_text(was, need)} to 1 */\n}}"
                    what = f"“{short(item['text'])}” is now easier to read: {ratio_text(was, need)} to 1 became {now} to 1"
                    if shared:
                        key = f"contrast {item['selector']}"
                        rule = f"{item['selector']} {{\n  color: {hex_of(colour)}{important};  /* {now} to 1 */\n}}"
                        if key in page.css and not strong or page.css.get(key) == rule:
                            continue
                        page.css[key], changed = rule, True
                        note(page, key, "contrast", what, before, rule)
                    elif where["mark"] is not None and where["mark"] not in inline:
                        inline[where["mark"]] = (f"color: {hex_of(colour)}{important}", what)
        if inline:
            # The styles block is part of this source, so take it out again before saving.
            plain_source = Source(page.text)
            edits = Edits(page, plain_source)
            shift = len(source.tags) - len(plain_source.tags)  # 1 if our <style> tag is there
            ours = max(n for n, tag in enumerate(source.tags) if tag.name == "style"
                       and attribute(source.start_tag(tag), "data-open-door")) if shift else None
            for mark, (style, what) in inline.items():
                tag = plain_source.tags[mark - (1 if ours is not None and mark > ours else 0)]
                old = attribute(plain_source.start_tag(tag), "style")
                old = old[2].rstrip("; ") + "; " if old and old[2].strip() else ""
                edits.fix("contrast", what, tag, {"style": old + style})
            edits.save()
            changed = True
    return changed


def common_colour(items):
    """One colour that is dark (or light) enough for every item, or None."""
    for item in items:
        colour = suggest(item["ink"], item["background"], needed(item["size"], item["weight"]))
        if colour and all(contrast(colour, other["background"]) >= needed(other["size"], other["weight"])
                          for other in items):
            return colour
    return None


def note(page, key, kind, what, before, after):
    """List a style fix once, even if it needed a second try."""
    old = next((fix for fix in page.fixes if fix.get("key") == key), None)
    if old:
        old["after"] = after
    else:
        page.fixes.append({"kind": kind, "what": what, "before": before, "after": after, "key": key})


async def fix_page(page):
    """Fix the page, check it again, and return (fixed text, results before, results after)."""
    edits = await fix_controls(page)
    if edits.tags:
        edits.save()
        if any(fix["kind"] == "button" for fix in page.fixes) and await lost_clicks(page):
            # Leave the page's controls alone rather than break one of them. A person has to do these.
            page.leave = {n for n, _ in enumerate(edits.source.tags)}
            page.text, page.fixes, page.css = page.original, [], {}
            edits = await fix_controls(page)
            edits.save()
    css, page.css = page.css, {}  # tags are edited before any styles are added
    edits = await fix_names(page)
    edits.save()
    page.css = css
    for strong in (False, True):
        if not await fix_styles(page, strong):
            break
    fixed = page.full_text()
    with page.copy(fixed) as copy:
        after = await check_file(copy, page.real_site)
    for (visitor, old, _), (_, new, error) in zip(page.before, after):
        if error:
            raise ValueError(f"The fixed page couldn’t be checked for the {visitor.lower()}, so it was left as it was.")
        if sum(len(g["items"]) for g in new["groups"]) > sum(len(g["items"]) for g in old["groups"]):
            raise ValueError(f"The fixes made the page worse for the {visitor.lower()}, so they were left out.")
    return fixed, page.before, after


async def fix_pasted(html):
    """Everything the website shows about a fixed page. Code is plain text there, never HTML."""
    page = Page(html)
    fixed, before, after = await fix_page(page)

    def cell(result):
        _, report, error = result
        return None if error else sum(len(group["items"]) for group in report["groups"])
    changes = [{"what": fix["what"], "why": WHY[fix["kind"]], "guess": fix.get("guess"), "clue": fix.get("clue"),
                "todo": fix.get("todo"), "before": without_marks(fix["before"])[:1000],
                "after": without_marks(fix["after"])[:1000]} for fix in page.fixes]
    return {"html": fixed if fixed != html else None, "changes": changes,
            "results": [{"visitor": old[0], "before": cell(old), "after": cell(new)} for old, new in zip(before, after)],
            "left": [{"visitor": visitor, "problem": item["problem"]} for visitor, _, item in problems_in(after)][:100]}


def fix_in_new_process(html):
    """For the website: a page that is slow to read is stopped for certain, whatever it is doing."""
    done = subprocess.run([sys.executable, __file__, "--pasted"], input=json.dumps(html).encode(), stdout=subprocess.PIPE,
                          timeout=PASTED_SECONDS + 20)
    return json.loads(done.stdout.splitlines()[-1]) if done.returncode == 0 and done.stdout else None


# ---- The words of the pull request's comment ----

def table(before, after):
    lines = ["| Page | Visitor | Before | After |", "| --- | --- | --- | --- |"]

    def cell(result):
        _, report, error = result
        number = sum(len(group["items"]) for group in report["groups"])
        return "⚠️ Could not finish" if error else f"❌ {count_of(number)}" if number else "✅ 0 problems"
    for name in before:
        for i, (visitor, _) in enumerate(VISITORS):
            lines.append(f"| {plain(name)} | {visitor} | {cell(before[name][i])} | {cell(after[name][i])} |")
    return lines


def describe(fixes, before, after, skipped):
    """What was fixed and what is left, as Markdown. conversation.py adds the commit around it."""
    left = [(name, visitor, item["problem"]) for name, results in after.items()
            for visitor, _, item in problems_in(results)]
    unfinished = [name for name, results in after.items() if any(error for _, _, error in results)]
    everything = [(name, fix) for name, listed in fixes.items() for fix in listed]
    guessed = [(name, fix) for name, fix in everything if fix.get("guess")]
    todo = [(name, fix) for name, fix in everything if fix.get("todo")]

    def flag(fix):
        return f" *({GUESSED})*" if fix.get("guess") else " *(Needs a person)*" if fix.get("todo") else ""

    def some(items, words):
        extra = [f"- And {len(items) - LISTED} more."] if len(items) > LISTED else []
        return [words(*item) for item in items[:LISTED]] + extra + [""]
    lines = []
    if everything:
        lines += ["**What was fixed**", ""] + some(everything, lambda name, fix: f"- {plain(fix['what'])}{flag(fix)}")
    if guessed:
        lines += [f"**🔎 {GUESSED}**", ""] + some(guessed, lambda name, fix:
                                                  f"- “{plain(fix['guess'])}” was guessed from {plain(fix['clue'])}, in {plain(name)}")
    if todo:
        lines += ["**✋ A person needs to write these**", "", "There was no reliable clue, so a placeholder is in the code. "
                  "The checks can’t tell a placeholder from a real name, so please replace each one.", ""]
        lines += some(todo, lambda name, fix: f"- “{plain(fix['todo'])}” in {plain(name)}")
    if left or unfinished or skipped:
        lines += ["**⚠️ Still to do by hand**", ""]
        lines += [f"- {plain(name)}: not fixed. {plain(reason)}" for name, reason in skipped.items()]
        lines += [f"- {plain(name)}: a check could not finish." for name in unfinished]
        lines += some(left, lambda name, visitor, problem: f"- {plain(name)}, {visitor.lower()}: {plain(problem)}")
    lines += ["<details><summary>Results for each visitor, and the code before and after</summary>", "", *table(before, after), ""]
    if any(fix["kind"] == "image" for _, fix in everything):
        lines += ["The checks don’t count images with no description, so those fixes don’t change the numbers above.", ""]
    for number, (name, fix) in enumerate(everything, 1):
        part = [f"**{number}. {plain(fix['what'])}**{flag(fix)}", "", f"{plain(name)}. **Why:** {plain(WHY[fix['kind']])}", "",
                "Before:", "", code_block(without_marks(fix["before"])), "",
                "After:", "", code_block(without_marks(fix["after"])), ""]
        if len("\n".join(lines + part)) > LONGEST_BODY:
            lines += [f"The other {len(everything) - number + 1} are in the commit, because the list is too long for GitHub.", ""]
            break
        lines += part
    lines += ["</details>"]
    if everything:
        lines += ["", "Please look at the page before merging. Styles are added inside each HTML page, because Open Door changes "
                      "only HTML files."]
    return "\n".join(lines)


async def main(folder, output, patterns):
    folder = Path(folder).resolve()
    names = matching_files(patterns, folder)
    files, fixes, before, after, skipped = {}, {}, {}, {}, {}
    for name in names:
        path = folder / name
        print(f"Fixing {name}")
        if path.is_symlink() or not path.resolve().is_relative_to(folder):
            skipped[name] = "It is a link to another file."
            continue
        page = None
        try:
            with open(path, encoding="utf-8", newline="") as file:  # keeps the file's own line endings
                page = Page(file.read(), path)
            fixed, before[name], after[name] = await fix_page(page)
            fixes[name] = page.fixes
        except Exception as error:  # the other pages can still be fixed
            skipped[name] = f"{type(error).__name__}: {str(error).splitlines()[0] if str(error) else 'no details'}"
            before[name] = after[name] = page and page.before or await check_file(str(path))
            continue
        if fixed != page.original:
            files[name] = fixed
        print(f"  {count_of(len(problems_in(before[name])))} before, {count_of(len(problems_in(after[name])))} after")
    total = {when: sum(len(problems_in(results)) for results in pages.values())
             for when, pages in (("was", before), ("now", after))}
    clean = not total["now"] and not skipped and not any(error for results in after.values() for _, _, error in results)
    report = {"files": files, **total, "clean": clean, "body": describe(fixes, before, after, skipped) if names else
              "No HTML files in this pull request match, so there was nothing to fix."}
    Path(output).write_text(json.dumps(report), encoding="utf-8")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if sys.argv[1:] == ["--pasted"]:
        pasted = json.loads(sys.stdin.buffer.read())
        print(json.dumps(asyncio.run(asyncio.wait_for(fix_pasted(pasted), PASTED_SECONDS))))
    else:
        asyncio.run(main(sys.argv[1], sys.argv[2], "\n".join(sys.argv[3:])))
