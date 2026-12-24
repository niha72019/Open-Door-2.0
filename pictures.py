"""Screenshots for the split view, with the place to draw the pink outline."""

# The box is a share of the window, so it fits a screenshot of any size.
BOX = """el => {
  if (!el || el === document.body || el === document.documentElement) return null;
  const r = el.getBoundingClientRect();
  const left = Math.max(0, r.left), top = Math.max(0, r.top);
  const right = Math.min(innerWidth, r.right), bottom = Math.min(innerHeight, r.bottom);
  if (right <= left || bottom <= top) return null;
  return {left: left / innerWidth, top: top / innerHeight,
          width: (right - left) / innerWidth, height: (bottom - top) / innerHeight};
}"""


async def snapshot(page, element=None, scroll=False):
    """A JPEG of the window, and the outline box of element (or None)."""
    try:
        if element and scroll:
            await element.evaluate("el => el.scrollIntoView({block: 'center', inline: 'nearest'})")
        box = await page.evaluate(BOX, element) if element else None
        return await page.screenshot(type="jpeg", quality=70, timeout=5000), box
    except Exception:
        return None, None  # a missing picture should not end the test
