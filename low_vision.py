"""The visitor with low vision. Zooms the page in and checks it with plain code, no AI.

Run:  python low_vision.py                (checks pages/broken.html)
      python low_vision.py some/page.html

The page is viewed at 200% zoom, and again 320 pixels wide (the WCAG reflow
test, like 400% zoom). It checks (a) text contrast against WCAG AA, (b) that
the page never needs sideways scrolling, and (c) that no text is cut off or
drawn on top of other text. Each stage is reported as it starts, and the end
shows the page at normal size and at 200% zoom side by side. Text on pictures or gradients can't be measured
and is counted separately. Not covered: iframes and shadow DOM.
"""
import asyncio
import base64
import math
import sys
from contextlib import asynccontextmanager

from checks import group_problems
from keyboard import REVEAL
from pictures import LOOK_AT, look_and_snap, snapshot
from safety import address_of, is_ours, open_browser, open_page

SHOWN_PER_KIND = 5  # problems that also get their own step in the split view

# Browser zoom at 200% on a 1280 by 800 screen leaves a 640 by 400 page, drawn
# with 2 screen pixels for each page pixel. Pictures stay 1280 by 800 either way.
VIEWS = [
    {"name": "at 200% zoom", "viewport": {"width": 640, "height": 400}, "zoom": 2,
     "intro": "Viewing at 200% zoom. On a 1280-pixel screen, the page is now 640 pixels wide, drawn twice as big.",
     "stages": ["contrast", "layout"],
     "layout": "Checking the layout at 200% zoom: sideways scrolling, and text cut off or overlapping."},
    {"name": "on a 320-pixel-wide screen", "viewport": {"width": 320, "height": 200}, "zoom": 4,
     "intro": "Checking 320px reflow: the page is now 320 pixels wide, the WCAG reflow test. That is like "
              "400% zoom, or a small phone.",
     "stages": ["layout", "contrast"],
     "layout": "Checking for sideways scrolling, and text cut off or overlapping, at 320 pixels wide."},
]
NORMAL = {"name": "at normal size", "viewport": {"width": 1280, "height": 800}, "zoom": 1}

# Finds the elements with problems again by their place in the page, brings the
# first into view, and returns the outline boxes of those on the screen.
OUTLINES = """paths => {
  const look = """ + LOOK_AT + """;
  const found = paths.map(p => p === 'body' ? document.body : document.querySelector('body > ' + p)).filter(Boolean);
  if (found[0]) found[0].scrollIntoView({block: 'center', inline: 'nearest', behavior: 'instant'});
  return found.map(el => look(el).box).filter(Boolean);
}"""

# Run in stages, so each can be reported as it starts: part is 'count', 'contrast' or 'layout'.
LOOK = r"""part => {
  const lv = window.__lv ||= {items: [], ids: new Map()};
  const keep = el => {
    if (!lv.ids.has(el)) { lv.ids.set(el, lv.items.length); lv.items.push(el); }
    return lv.ids.get(el);
  };
  const SKIP = 'script, style, noscript, template, svg *';
  const clean = text => (text || '').replace(/\s+/g, ' ').trim();
  const short = text => { text = clean(text); return text.length > 60 ? text.slice(0, 57) + '…' : text; };
  const seen = el => el.checkVisibility({visibilityProperty: true, opacityProperty: true});
  const path = el => {
    const parts = [];
    for (let e = el; e && e !== document.body; e = e.parentElement) {
      let n = 1;
      for (let s = e.previousElementSibling; s; s = s.previousElementSibling) if (s.tagName === e.tagName) n++;
      parts.unshift(`${e.tagName.toLowerCase()}:nth-of-type(${n})`);
    }
    return parts.join('>') || 'body';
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
  const about = el => ({id: keep(el), path: path(el), selector: selector(el), tag: el.tagName.toLowerCase()});
  const toPage = r => ({left: r.left + scrollX, top: r.top + scrollY, right: r.right + scrollX, bottom: r.bottom + scrollY});
  const union = rects => rects.reduce((u, r) => ({left: Math.min(u.left, r.left), top: Math.min(u.top, r.top),
    right: Math.max(u.right, r.right), bottom: Math.max(u.bottom, r.bottom)}));

  // The part of the page an element shows its contents in, inside its border.
  const inside = el => {
    const b = el.getBoundingClientRect();
    const left = b.left + el.clientLeft + scrollX, top = b.top + el.clientTop + scrollY;
    return {left, top, right: left + el.clientWidth, bottom: top + el.clientHeight};
  };
  // Boxes that hide what doesn't fit, or scroll it out of sight, limit where text shows.
  const limits = new Map();
  const visibleArea = el => {
    if (!el || el === document.documentElement) return null;
    if (limits.has(el)) return limits.get(el);
    let area = visibleArea(el.parentElement);
    const s = getComputedStyle(el);
    if (s.overflowX !== 'visible' || s.overflowY !== 'visible') {
      const own = inside(el);
      if (s.overflowX === 'visible') { own.left = -Infinity; own.right = Infinity; }
      if (s.overflowY === 'visible') { own.top = -Infinity; own.bottom = Infinity; }
      area = area ? {left: Math.max(area.left, own.left), top: Math.max(area.top, own.top),
                     right: Math.min(area.right, own.right), bottom: Math.min(area.bottom, own.bottom)} : own;
    }
    limits.set(el, area);
    return area;
  };

  // ---- Every visible piece of text, with a box for each line ----
  const texts = [];
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let node; (node = walker.nextNode()) && texts.length < 3000;) {
    const el = node.parentElement;
    if (!clean(node.data) || !el || el.matches(SKIP) || !seen(el)) continue;
    const own = el.getBoundingClientRect();
    if (own.width <= 2 || own.height <= 2) continue;  // hidden on purpose, for screen readers only
    const range = document.createRange();
    range.selectNodeContents(node);
    const rects = [...range.getClientRects()].filter(r => r.width > 0 && r.height > 0).map(toPage);
    if (!rects.length) continue;
    const all = union(rects);
    if (all.right <= 0 || all.bottom <= 0) continue;  // moved off the page on purpose
    texts.push({node, el, rects, all});
  }
  if (part === 'count') return new Set(texts.filter(t => !t.el.closest(':disabled')).map(t => t.el)).size;

  if (part === 'contrast') {
    // ---- Colours: let the browser paint one pixel, which works for any colour format ----
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = 1;
    const paint = canvas.getContext('2d', {willReadFrequently: true});
    const rgba = colour => {
      paint.clearRect(0, 0, 1, 1);
      paint.fillStyle = '#000';
      paint.fillStyle = colour;
      paint.fillRect(0, 0, 1, 1);
      const d = paint.getImageData(0, 0, 1, 1).data;
      return [d[0], d[1], d[2], d[3] / 255];
    };
    const over = (top, under) => [0, 1, 2].map(i => top[i] * top[3] + under[i] * (1 - top[3]));

    const contrast = [];
    let pictures = 0;
    const start = [scrollX, scrollY];
    const done = new Set();
    for (const t of texts) {
      if (done.has(t.el) || t.el.closest(':disabled')) continue;  // switched-off controls are exempt
      done.add(t.el);
      const r = t.rects[0];
      const x = (r.left + r.right) / 2, y = (r.top + r.bottom) / 2;
      // The browser only says what is under a point inside the window, so bring the text into view.
      if (x < scrollX || x >= scrollX + innerWidth || y < scrollY || y >= scrollY + innerHeight)
        scrollTo({left: x - innerWidth / 2, top: y - innerHeight / 2, behavior: 'instant'});
      // Everything drawn at that point, from the top down. The first solid colour under
      // the text is its background, mixed with any see-through colours above it.
      const stack = document.elementsFromPoint(x - scrollX, y - scrollY);
      let layers = stack.includes(t.el) ? stack.slice(stack.indexOf(t.el)) : [];
      if (!layers.length) for (let e = t.el; e; e = e.parentElement) layers.push(e);
      const colours = [];
      let picture = false;
      for (const layer of layers) {
        const s = getComputedStyle(layer);
        if (s.backgroundImage !== 'none' || (layer !== t.el && layer.matches('img, video, canvas, picture, svg, iframe'))) {
          picture = true;
          break;
        }
        const c = rgba(s.backgroundColor);
        if (c[3] > 0) colours.push(c);
        if (c[3] >= 0.999) break;
      }
      if (picture) { pictures++; continue; }
      let background = [255, 255, 255];  // the browser's own background
      for (const c of colours.reverse()) background = over(c, background);
      // See-through text and faded parents make text paler.
      let opacity = 1;
      for (let e = t.el; e; e = e.parentElement) opacity *= parseFloat(getComputedStyle(e).opacity);
      const s = getComputedStyle(t.el);
      const ink = rgba(s.color);
      contrast.push({...about(t.el), text: short(t.el.innerText || t.node.data),
        ink: over([ink[0], ink[1], ink[2], ink[3] * opacity], background), background,
        size: parseFloat(s.fontSize), weight: parseInt(s.fontWeight) || 400});
    }
    scrollTo({left: start[0], top: start[1], behavior: 'instant'});
    return {contrast, pictures};
  }

  // ---- The CSS behind each layout problem, as it is and repaired ----
  // The value written in the page's styles, or '' if there is none we may read.
  const written = (el, name) => {
    let value = el.style.getPropertyValue(name);
    if (value) return value;
    const search = rules => {
      for (const rule of rules) {
        if (rule.selectorText) {
          try { if (el.matches(rule.selectorText)) value = rule.style.getPropertyValue(name) || value; } catch {}
        } else if (rule.cssRules && (!rule.media || matchMedia(rule.media.mediaText).matches)) search(rule.cssRules);
      }
    };
    for (const sheet of document.styleSheets) try { search(sheet.cssRules); } catch {}  // another site's styles
    return value;
  };
  const css = (el, lines) => `${selector(el)} {\n${lines.map(line => `  ${line};`).join('\n')}\n}`;
  const now = (el, name) => written(el, name) || getComputedStyle(el).getPropertyValue(name);
  const fixedSize = value => /^[\d.]+(px|r?em|pt|cm|in|ch|vw)$/.test(value) && parseFloat(value) > 0;

  const repairWide = el => {
    const parts = [el, ...[...el.querySelectorAll('*')].slice(0, 200).filter(e => !e.matches(SKIP) && sticksOut(e))];
    for (const e of parts) {
      const before = [], after = [];
      const width = written(e, 'width'), least = written(e, 'min-width'), wrap = getComputedStyle(e).whiteSpace;
      if (fixedSize(width)) { before.push(`width: ${width}`); after.push('width: 100%', `max-width: ${width}`); }
      if (fixedSize(least)) { before.push(`min-width: ${least}`); after.push('min-width: 0'); }
      if (['nowrap', 'pre'].includes(wrap)) { before.push(`white-space: ${wrap}`); after.push('white-space: normal'); }
      if (before.length) return [css(e, before), css(e, [...after, 'overflow-wrap: anywhere'])];
    }
    return [css(el, [`width: ${getComputedStyle(el).width}`]), css(el, ['max-width: 100%', 'overflow-wrap: anywhere'])];
  };
  const repairClipped = (el, cutY) => {
    const s = getComputedStyle(el), before = [`overflow: ${s.overflow}`], after = ['overflow: visible'];
    if (cutY) {
      const most = written(el, 'max-height'), height = fixedSize(most) ? most : now(el, 'height');
      before.push(`${fixedSize(most) ? 'max-height' : 'height'}: ${height}`);
      after.push(...(fixedSize(most) ? ['max-height: none'] : ['height: auto', `min-height: ${height}`]));
    }
    if (s.whiteSpace === 'nowrap') { before.push('white-space: nowrap'); after.push('white-space: normal'); }
    return [css(el, before), css(el, after)];
  };
  const repairOverlap = (one, two) => {
    for (const [start, other] of [[one, two], [two, one]])
      for (let e = start; e && !e.contains(other); e = e.parentElement) {
        const s = getComputedStyle(e), before = [], after = [];
        if (s.position !== 'static') {
          before.push(`position: ${s.position}`);
          for (const side of ['top', 'right', 'bottom', 'left']) {
            const value = written(e, side);
            if (value && value !== 'auto') before.push(`${side}: ${value}`);
          }
          after.push('position: static');
        }
        for (const side of ['margin-top', 'margin-bottom', 'margin-left', 'margin-right'])
          if (parseFloat(s.getPropertyValue(side)) < 0) { before.push(`${side}: ${now(e, side)}`); after.push(`${side}: 0`); }
        if (fixedSize(written(e, 'height'))) { before.push(`height: ${written(e, 'height')}`); after.push('height: auto'); }
        if (before.length) return [css(e, before), css(e, after)];
      }
    return [css(one, [`line-height: ${now(one, 'line-height')}`]), css(one, ['height: auto', 'line-height: 1.5'])];
  };

  // ---- Sideways scrolling ----
  const width = document.documentElement.clientWidth;
  const pageWidth = Math.max(document.documentElement.scrollWidth, document.body.scrollWidth);
  const wide = [];
  const sticksOut = el => el.getBoundingClientRect().right + scrollX > width + 1;
  if (pageWidth > width + 1) {
    const candidates = sticksOut(document.body) ? [document.body] : document.body.querySelectorAll('*');
    for (const el of candidates) {
      if (wide.length >= 10) break;
      if (el.matches(SKIP) || !seen(el)) continue;
      const r = el.getBoundingClientRect();
      if (r.width < 1 || r.height < 1 || !sticksOut(el)) continue;
      // Report the outermost element that sticks out, not everything inside it.
      if (el !== document.body && el.parentElement !== document.body && sticksOut(el.parentElement)) continue;
      let excused = false;  // inside its own scrolling box, or fixed to the window
      for (let up = el; up && up !== document.body; up = up.parentElement) {
        const s = getComputedStyle(up);
        if (s.position === 'fixed' || (up !== el && s.overflowX !== 'visible')) { excused = true; break; }
      }
      if (excused) continue;
      wide.push({...about(el), text: short(el.innerText), right: Math.round(r.right + scrollX),
                 css: repairWide(el)});
    }
  }

  // ---- Text cut off by a box too small for it ----
  const clipped = [];
  const hides = value => value === 'hidden' || value === 'clip';
  for (const el of [document.body, ...document.body.querySelectorAll('*')]) {
    if (clipped.length >= 20) break;
    if (el.matches(SKIP)) continue;
    const s = getComputedStyle(el);
    const cutsX = hides(s.overflowX), cutsY = hides(s.overflowY);
    if ((!cutsX && !cutsY) || !seen(el)) continue;
    const b = el.getBoundingClientRect();
    if (b.width <= 2 || b.height <= 2) continue;
    const box = inside(el);
    for (const t of texts) {
      if (!el.contains(t.node)) continue;
      const u = t.all;
      // Text partly inside and partly outside is cut. Text wholly outside, such as
      // the next slide of a slideshow, is left alone.
      const cutY = cutsY && ((u.bottom > box.bottom + 3 && u.top < box.bottom - 3) ||
                             (u.top < box.top - 3 && u.bottom > box.top + 3));
      const cutX = cutsX && ((u.right > box.right + 3 && u.left < box.right - 3) ||
                             (u.left < box.left - 3 && u.right > box.left + 3));
      if (cutX || cutY) {
        clipped.push({...about(el), text: short(el.innerText || t.node.data), css: repairClipped(el, cutY)});
        break;
      }
    }
  }

  // ---- Text drawn on top of other text ----
  const lines = [];
  texts.forEach((t, i) => {
    const area = visibleArea(t.el);
    for (const r of t.rects) {
      const v = area ? {left: Math.max(r.left, area.left), top: Math.max(r.top, area.top),
                        right: Math.min(r.right, area.right), bottom: Math.min(r.bottom, area.bottom)} : r;
      if (v.right - v.left > 1 && v.bottom - v.top > 1) lines.push({...v, i});
    }
  });
  lines.sort((a, b) => a.top - b.top);
  const overlaps = [], pairs = new Set();
  for (let a = 0; a < lines.length && overlaps.length < 10; a++) {
    for (let b = a + 1; b < lines.length && lines[b].top < lines[a].bottom; b++) {
      const A = lines[a], B = lines[b];
      if (A.i === B.i) continue;
      const w = Math.min(A.right, B.right) - Math.max(A.left, B.left);
      const h = Math.min(A.bottom, B.bottom) - Math.max(A.top, B.top);
      if (w <= 3 || h <= 3) continue;
      const smaller = Math.min((A.right - A.left) * (A.bottom - A.top), (B.right - B.left) * (B.bottom - B.top));
      if (w * h < 0.3 * smaller) continue;  // lines that only just touch are fine
      const [ta, tb] = [texts[A.i], texts[B.i]];
      const key = [A.i, B.i].sort().join();
      if (pairs.has(key)) continue;
      pairs.add(key);
      overlaps.push({...about(ta.el), text: short(ta.node.data), other: short(tb.node.data), otherId: keep(tb.el),
                     css: repairOverlap(ta.el, tb.el)});
    }
  }
  return {width, pageWidth, wide, clipped, overlaps};
}"""

GROUPS = {
    "contrast": {
        "title": ("1 piece of text is too faint to read", "{n} pieces of text are too faint to read"),
        "why": "Pale text on a pale background fades away for people with low vision, and for everyone "
               "in bright sunlight or on a cheap screen.",
        "how": "Make the text darker, or the background lighter, until the contrast is at least 4.5 to 1 "
               "(3 to 1 for large text). We suggest a close colour that passes.",
    },
    "sideways": {
        "title": ("1 item makes the page scroll sideways", "{n} items make the page scroll sideways"),
        "why": "When text is zoomed in or the screen is narrow, people have to scroll left and right "
               "along every line, and easily lose their place.",
        "how": "Let things shrink to fit the screen: avoid fixed widths, use max-width: 100% instead, "
               "and let long text wrap onto the next line.",
    },
    "clipped": {
        "title": ("1 piece of text is cut off", "{n} pieces of text are cut off"),
        "why": "When text gets bigger, a box with a fixed size hides the words that no longer fit, "
               "so people never see them.",
        "how": "Let boxes grow with their text: use min-height instead of height, and don’t use "
               "overflow: hidden on boxes that hold text.",
    },
    "overlap": {
        "title": ("Text overlaps other text in 1 place", "Text overlaps other text in {n} places"),
        "why": "Words drawn on top of other words can’t be read by anyone, and people who zoom in "
               "run into this most.",
        "how": "Avoid fixed positions for text, so items can move out of each other’s way when there "
               "is less room.",
    },
}


def channel(value):
    """How bright one colour channel (0 to 255) looks, on a straight 0 to 1 scale."""
    c = value / 255
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def luminance(rgb):
    """How bright a colour looks, from 0 (black) to 1 (white). Our eyes see green best."""
    red, green, blue = (channel(c) for c in rgb)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(a, b):
    """The WCAG contrast ratio, from 1 (the same colour) to 21 (black on white)."""
    lighter, darker = sorted((luminance(a), luminance(b)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def needed(size, weight):
    """WCAG AA: large text is at least 24px, or at least 18.66px (14pt) and bold."""
    return 3.0 if size >= 24 or (size >= 18.66 and weight >= 700) else 4.5


def suggest(ink, background, need):
    """The closest darker (or lighter) version of the text colour that passes."""
    target = (0, 0, 0) if contrast((0, 0, 0), background) >= contrast((255, 255, 255), background) else (255, 255, 255)
    for step in range(1, 101):
        colour = tuple(round(c + (t - c) * step / 100) for c, t in zip(ink, target))
        if contrast(colour, background) >= need:
            return colour
    return None


def hex_of(rgb):
    return "#" + "".join(f"{round(c):02x}" for c in rgb)


def ratio_text(ratio, need):
    """1 decimal place, unless rounding would make a failing ratio look like a pass."""
    text = f"{ratio:.1f}"
    return f"{math.floor(ratio * 100) / 100:.2f}" if ratio < need <= float(text) else text


def contrast_problem(item):
    ink, background = [round(c) for c in item["ink"]], [round(c) for c in item["background"]]
    ratio, need = contrast(ink, background), needed(item["size"], item["weight"])
    if ratio >= need:
        return None
    size = "Large text" if need == 3 else "Text this size"
    sentence = (f"“{item['text']}” is {hex_of(ink)} on {hex_of(background)}: a contrast of "
                f"{ratio_text(ratio, need)} to 1. {size} needs at least {need:g} to 1.")
    better = suggest(ink, background, need)
    before = f"{item['selector']} {{\n  color: {hex_of(ink)};  /* {ratio_text(ratio, need)} to 1 */\n}}"
    after = (f"{item['selector']} {{\n  color: {hex_of(better)};  /* {ratio_text(contrast(better, background), need)}"
             f" to 1 */\n}}") if better else f"/* Change the background of {item['selector']} too. */"
    return sentence, before, after


@asynccontextmanager
async def open_view(page_path, real_site, view):
    async with open_browser(real_site, viewport=view["viewport"], zoom=view["zoom"]) as context:
        page = await open_page(context, address_of(page_path))
        if is_ours(page_path):
            await page.evaluate(REVEAL)
        yield page


def compare_page(normal, zoomed, total):
    """A page showing two screenshots side by side, with the problems outlined."""
    def half(label, picture, boxes):
        count = (f'<p>{len(boxes)} of the {total} problem places {"is" if len(boxes) == 1 else "are"} in view</p>'
                 if total else "")
        outlines = "".join(
            f'<div class="outline" style="left:{b["left"] * 100:.2f}%;top:{b["top"] * 100:.2f}%;'
            f'width:{b["width"] * 100:.2f}%;height:{b["height"] * 100:.2f}%"></div>' for b in boxes)
        image = base64.b64encode(picture).decode()
        return (f'<figure><figcaption>{label}</figcaption><div class="shot">'
                f'<img src="data:image/jpeg;base64,{image}" alt="">{outlines}</div>{count}</figure>')

    return f"""<!DOCTYPE html><html><head><style>
body {{ margin: 0; width: 1280px; height: 800px; box-sizing: border-box; padding: 0 16px; display: flex;
       gap: 16px; align-items: center; background: #ece3d5; color: #2b2230; font: 700 26px/1.2 system-ui, sans-serif; }}
figure {{ margin: 0; flex: 1; }}
figcaption {{ margin-bottom: 12px; }}
p {{ margin: 12px 0 0; font-weight: 400; font-size: 22px; }}
.shot {{ position: relative; overflow: hidden; border: 2px solid #2b2230; border-radius: 6px; }}
img {{ display: block; width: 100%; }}
.outline {{ position: absolute; border-radius: 2px; box-shadow: 0 0 0 1px white, 0 0 0 4px #ff1f8f, 0 0 0 5px #2b2230; }}
</style></head><body>{half("Normal size", *normal)}{half("200% zoom", *zoomed)}</body></html>"""


async def side_by_side(page_path, real_site, paths):
    """One picture of the page at normal size and at 200% zoom, with the problems outlined."""
    shots = []
    for view in (NORMAL, VIEWS[0]):
        async with open_view(page_path, real_site, view) as page:
            boxes = await page.evaluate(OUTLINES, paths)
            shots.append((await page.screenshot(type="jpeg", quality=80), boxes))
    async with open_browser() as context:
        page = await context.new_page()
        await page.set_content(compare_page(*shots, len(paths)))
        return await page.screenshot(type="jpeg", quality=75)


async def check_low_vision(page_path, real_site=False, on_step=None, pace=0):
    """Test one page. Returns everything the results screen needs.

    on_step(step, picture) is called as each stage starts and as problems are found,
    at most once every pace seconds.
    """
    steps, problems, found, outlined = [], [], set(), []
    checked = pictures = 0
    clock = asyncio.get_running_loop().time
    last = [0.0]

    async def add_step(text, problem=False, picture=None, box=None, **extra):
        if pace:
            await asyncio.sleep(max(0, last[0] + pace - clock()))
        last[0] = clock()
        step = {"action": "", "text": text, "box": box, "problem": problem, **extra}
        steps.append(step)
        if on_step:
            on_step(step, picture)

    def fresh(kind, item, sentence, before=None, after=None):
        """The problem, unless the same element had it in an earlier view."""
        if (kind, item["path"]) in found:
            return []
        found.add((kind, item["path"]))
        return [(kind, sentence, item, before, after)]

    async def show(page, new):
        """Add each new problem, with a step and picture for the first few of each kind."""
        shown = {}
        for kind, sentence, item, before, after in new:
            problems.append({"kind": kind, "problem": sentence, "step": len(steps) + 1,
                             "html": before, "fixed_html": after})
            outlined.append(item["path"])
            shown[kind] = shown.get(kind, 0) + 1
            if shown[kind] <= SHOWN_PER_KIND:
                element = await page.evaluate_handle("i => window.__lv.items[i]", item["id"])
                picture, box, unseen = await look_and_snap(page, element, scroll=True)
                await add_step(f"Problem: {sentence}", True, picture, box, **({"unseen": unseen} if unseen else {}))
            else:
                problems[-1]["step"] = None
        for kind, count in shown.items():
            if count > SHOWN_PER_KIND:
                await add_step(f"And {count - SHOWN_PER_KIND} more like this, listed in the results.", True)

    for number, view in enumerate(VIEWS):
        async with open_view(page_path, real_site, view) as page:
            picture, box = await snapshot(page)
            await add_step(view["intro"], picture=picture, box=box)
            for stage in view["stages"]:
                new = []
                if stage == "contrast":
                    count = await page.evaluate(LOOK, "count")
                    again = " again, at this size" if number else ""
                    await add_step(f"Checking contrast on {count} piece{'' if count == 1 else 's'} of text{again}.")
                    seen = await page.evaluate(LOOK, "contrast")
                    checked = max(checked, len(seen["contrast"]))
                    pictures = max(pictures, seen["pictures"])
                    for item in seen["contrast"]:
                        result = contrast_problem(item)
                        if result:
                            new += fresh("contrast", item, *result)
                    if not new and number:
                        await add_step("No new contrast problems at this size.")
                    elif not new:
                        measured, on_pictures = len(seen["contrast"]), seen["pictures"]
                        text = f"All {measured} that could be measured {'is' if measured == 1 else 'are'} dark enough."
                        if on_pictures:
                            text += (f" {on_pictures} {'sits' if on_pictures == 1 else 'sit'} on pictures or colour "
                                     f"gradients, which code can’t measure.")
                        await add_step(text)
                else:
                    await add_step(view["layout"])
                    seen = await page.evaluate(LOOK, "layout")
                    for item in seen["wide"]:
                        what = f"The box starting “{item['text']}”" if item["text"] else f"A {item['tag']} element"
                        new += fresh("sideways", item, f"{what} reaches {item['right']} pixels across, but the page "
                                                       f"is only {seen['width']} pixels wide, so people must scroll "
                                                       f"sideways.", *item["css"])
                    for item in seen["clipped"]:
                        new += fresh("clipped", item, f"“{item['text']}” is cut off {view['name']}: its box is too "
                                                      f"small for the words.", *item["css"])
                    for item in seen["overlaps"]:
                        new += fresh("overlap", item, f"“{item['text']}” and “{item['other']}” are drawn on top of "
                                                      f"each other {view['name']}.", *item["css"])
                    if seen["pageWidth"] > seen["width"] + 1:
                        await add_step(f"Problem: the page is {seen['pageWidth']} pixels wide but the screen is "
                                       f"{seen['width']}, so people must scroll sideways.", True)
                    elif new:
                        await add_step("The page fits the width, with no sideways scrolling.")
                    else:
                        cut = "nothing new is" if seen["clipped"] or seen["overlaps"] else "no text is"
                        await add_step(f"The page fits the width, with no sideways scrolling, and {cut} cut off "
                                       f"or overlapping.")
                await show(page, new)

    await add_step("Comparing the page at normal size with 200% zoom…")
    try:
        comparison = await side_by_side(page_path, real_site, list(dict.fromkeys(outlined)))
    except asyncio.CancelledError:
        raise
    except Exception as error:
        print("Side-by-side picture not made:", type(error).__name__, "-", error)
        comparison = None
    if comparison:
        marks = "The pink outlines mark the problems found." if problems else "No problems were found to outline."
        await add_step(f"Side by side: normal size on the left, 200% zoom on the right. {marks}", picture=comparison,
                       alt="The page at normal size on the left and at 200% zoom on the right"
                           + (", with the problems outlined in pink." if problems else "."))
    else:
        await add_step("The side-by-side picture couldn’t be made this time.")

    groups = group_problems(problems, GROUPS)
    story = f"Open Door looked at the page at 200% zoom and 320 pixels wide, and checked the contrast of " \
            f"{checked} piece{'' if checked == 1 else 's'} of text."
    if pictures:
        story += (f" {pictures} more {'sits' if pictures == 1 else 'sit'} on pictures or colour gradients, "
                  f"which code can’t measure, so check {'it' if pictures == 1 else 'those'} by eye.")
    if not problems:
        story += " All of it was clear enough, the page fit the screen, and no text was cut off or overlapping."
    problem_steps = [p["step"] for p in problems if p["step"]]
    checked_by = ("Checked by code, with no AI. Contrast is worked out from the colours the browser actually "
                  "draws, using the WCAG formula.")
    if is_ours(page_path):
        checked_by += " The hidden request form was opened first, so it was checked too."
    report = {
        "done": not problems,
        "ended": "finished",
        "story": story,
        "checked_by": checked_by,
        "key_step": min(problem_steps) if problem_steps else len(steps),
        "key_step_is_alert": bool(problem_steps),
        "groups": groups,
        "steps": steps,
    }
    if comparison:  # the side-by-side picture sums up the whole test
        report.update(key_step=len(steps), key_label="Normal size and 200% zoom, side by side")
    return report


def print_step(step, picture):
    print(("  ! " if step["problem"] else "    ") + step["text"])


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    report = asyncio.run(check_low_vision(sys.argv[1] if len(sys.argv) > 1 else "pages/broken.html",
                                          on_step=print_step))
    print("\nRESULT:", "NO PROBLEMS" if report["done"] else "PROBLEMS FOUND")
    print(report["story"])
    for group in report["groups"]:
        print(f"\n{group['title']}")
        for item in group["items"]:
            print("  -", item["problem"])
