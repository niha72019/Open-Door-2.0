"""Items the keyboard can land on although nobody can see them, and how to repair them."""
from pictures import LOOK_AT

SPOKEN = {"textbox": "text box", "radio": "radio button", "generic": "item", "StaticText": "text"}
REASONS = {
    "small": "it has no size on the screen",
    "off-screen": "it is off the screen",
    "transparent": "it is completely see-through",
    "hidden": "it is hidden or cut away",
    "covered": "something else on the page, such as a pop-up, is covering it",
}
GROUP = {
    "title": ("The keyboard lands on something you can’t see", "The keyboard lands on {n} things you can’t see"),
    "why": "People using a keyboard lose their place, and may open or change something without knowing it is there. "
           "Screen readers read these items out too, although they aren’t meant to be used yet.",
    "how": "If people need the item, make sure it can be seen when the keyboard reaches it. If they don’t need it "
           "yet, hide it from the keyboard too. While a pop-up is open, switch off the page behind it.",
}

# The code as it is now, and the same code repaired. What to repair depends on why it can't be seen.
REPAIR = """el => {
  const {unseen, cover} = (""" + LOOK_AT + """)(el);
  const shell = (e, attribute) => {
    const copy = e.cloneNode(e === el);
    if (e !== el) copy.textContent = '…';
    if (attribute) copy.setAttribute(attribute, '');
    return copy.outerHTML;
  };
  if (unseen === 'covered' && cover) {
    // The two neighbours in the page's code that hold the item and whatever covers it.
    let top = cover, behind = el;
    while (top.parentElement && !top.parentElement.contains(el)) top = top.parentElement;
    while (behind.parentElement && !behind.parentElement.contains(top)) behind = behind.parentElement;
    const r = cover.getBoundingClientRect();
    let popup = cover.contains(el);
    for (let e = cover; e && !e.contains(el); e = e.parentElement) {  // the cover can be a small part of a pop-up
      const {width, height} = e.getBoundingClientRect();
      popup ||= width * height > innerWidth * innerHeight * 0.2 || e.matches('dialog, [role=dialog], [aria-modal]');
    }
    if (popup)
      return [shell(behind), shell(behind, 'inert')];
    const side = r.top + r.height / 2 < innerHeight / 2 ? 'top' : 'bottom';  // a bar that stays in place
    const now = getComputedStyle(document.documentElement)[side === 'top' ? 'scrollPaddingTop' : 'scrollPaddingBottom'];
    const css = size => `html {\n  scroll-padding-${side}: ${size};\n}`;
    return [css(now), css(`${Math.ceil(r.height) + 10}px`)];
  }
  if ((el.getAttribute('href') || '').startsWith('#')) {  // a “skip to content” link, which should appear
    const part = el.id ? '#' + CSS.escape(el.id) : 'a' + (el.classList[0] ? '.' + CSS.escape(el.classList[0]) : '');
    return [el.outerHTML, `${el.outerHTML}\n<style>\n  ${part}:focus {\n    position: fixed; top: 10px; left: 10px; width: auto; ` +
      `height: auto;\n    clip-path: none; opacity: 1; transform: none;\n  }\n</style>`];
  }
  return [shell(el), shell(el, 'hidden')];
}"""


def name_of(node):
    """Roughly what the item is called, such as “Send request” button."""
    role = node.get("role", {}).get("value", "item") if node else "item"
    name = " ".join((node or {}).get("name", {}).get("value", "").split())[:60]
    return f"“{name}” {SPOKEN.get(role, role)}" if name else f"{SPOKEN.get(role, role)} with no name"


async def repair(page, element):
    """(HTML now, repaired HTML), or (None, None) if the page changed meanwhile."""
    try:
        return await page.evaluate(REPAIR, element)
    except Exception:
        return None, None
