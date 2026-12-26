"""Screenshots for the split view, with the place to draw the pink outline."""

# Can a person see this item, and where is it? Gives {box, unseen, cover}. unseen is the reason
# it can't be seen, and then there is no box, so nothing is outlined on an empty part of the
# picture. cover is what lies on top of it. The box is a share of the window, so it fits a
# screenshot of any size.
LOOK_AT = """el => {
  if (!el || el === document.body || el === document.documentElement) return {box: null, unseen: null, cover: null};
  const big = r => r.width > 2 && r.height > 2;  // smaller is hidden on purpose, for screen readers only
  const opacity = e => { let o = 1; for (; e; e = e.parentElement) o *= parseFloat(getComputedStyle(e).opacity); return o; };
  const inWindow = r => {
    const left = Math.max(0, r.left), top = Math.max(0, r.top);
    const right = Math.min(innerWidth, r.right), bottom = Math.min(innerHeight, r.bottom);
    return right - left > 1 && bottom - top > 1 ? {left, top, right, bottom} : null;
  };
  const solid = e => {
    const s = getComputedStyle(e);
    if (opacity(e) < 0.9) return false;
    if (e.matches('img, video, canvas, iframe')) return true;
    const alpha = s.backgroundColor.match(/^rgba\\(.*,\\s*([\\d.]+)\\)$|\\/\\s*([\\d.]+)(%?)\\)$/);
    const a = !alpha ? 1 : alpha[1] ? +alpha[1] : +alpha[2] / (alpha[3] ? 100 : 1);
    return s.backgroundColor !== 'transparent' && a >= 0.9;
  };
  // Looks at a few points of one item. Points that are cut away have no trace of it.
  const look = item => {
    const boxes = [...item.getClientRects()].filter(big);
    if (!boxes.length) return {unseen: 'small'};
    const shown = boxes.map(inWindow).filter(Boolean);
    if (!shown.length) return {unseen: 'off-screen'};
    if (opacity(item) < 0.05) return {unseen: 'transparent'};
    if (getComputedStyle(item).visibility !== 'visible') return {unseen: 'hidden'};
    const root = item.getRootNode();
    let cover = null;
    if (getComputedStyle(item).pointerEvents !== 'none') {  // or the browser won't say what is there
      for (const r of shown) for (const x of [0.1, 0.5, 0.9]) for (const y of [0.15, 0.5, 0.85]) {
        const layers = root.elementsFromPoint(r.left + (r.right - r.left) * x, r.top + (r.bottom - r.top) * y);
        const place = layers.findIndex(e => e === item || item.contains(e));
        if (place < 0) continue;
        const above = layers.slice(0, place).find(solid);
        if (!above) return {rects: shown};
        cover ||= above;
      }
      return cover ? {unseen: 'covered', cover} : {unseen: 'hidden'};
    }
    return {rects: shown};
  };
  let found = look(el);
  // A link can have no size of its own while the picture inside it does.
  if (['small', 'hidden', 'off-screen'].includes(found.unseen))
    for (const inner of [...el.querySelectorAll('*')].slice(0, 40)) {
      const seen = look(inner);
      if (!seen.unseen) { found = seen; break; }
    }
  // A tick box is often hidden on purpose, with its label or a drawing in its place.
  if (found.unseen && found.unseen !== 'covered' && el.matches('input, select')) {
    const nearby = [...(el.labels || [])];
    if (found.unseen === 'transparent') nearby.push(...el.parentElement.children);
    for (const other of nearby) {
      const seen = other === el ? {unseen: 'transparent'} : look(other);
      if (!seen.unseen) { found = seen; break; }
    }
  }
  if (found.unseen) return {box: null, unseen: found.unseen, cover: found.cover || null};
  const left = Math.min(...found.rects.map(r => r.left)), top = Math.min(...found.rects.map(r => r.top));
  const right = Math.max(...found.rects.map(r => r.right)), bottom = Math.max(...found.rects.map(r => r.bottom));
  return {unseen: null, cover: null, box: {left: left / innerWidth, top: top / innerHeight,
          width: (right - left) / innerWidth, height: (bottom - top) / innerHeight}};
}"""
SEEN = "el => { const {box, unseen} = (" + LOOK_AT + ")(el); return {box, unseen}; }"
SETTLED = """() => new Promise(done => {  // smooth scrolling is over, or has taken too long
  let last = null, still = 0, frames = 0;
  const check = () => {
    const now = scrollX + ',' + scrollY;
    still = now === last ? still + 1 : 0;
    last = now;
    still > 5 || ++frames > 90 ? done() : requestAnimationFrame(check);
  };
  check();
  setTimeout(done, 2000);
})"""


async def look_and_snap(page, element=None, scroll=False):
    """(JPEG of the window, outline box or None, why the item can't be seen or None).

    The page can still be moving, for example after scrolling. So the place is measured before
    and after the picture is taken, until both agree and the outline is sure to fit the picture.
    """
    try:
        if element and scroll:
            await element.evaluate("el => el.scrollIntoView({block: 'center', inline: 'nearest'})")
        if element:
            await page.evaluate(SETTLED)
        picture, seen = None, {"box": None, "unseen": None}
        for _ in range(4):
            before = await page.evaluate(SEEN, element) if element else seen
            picture = await page.screenshot(type="jpeg", quality=70, timeout=5000)
            seen = await page.evaluate(SEEN, element) if element else seen
            if _close(before, seen):
                return picture, seen["box"], seen["unseen"]
        return picture, None, seen["unseen"]  # it never kept still, so no outline would be right
    except Exception:
        return None, None, None  # a missing picture should not end the test


def _close(one, two):
    if one["unseen"] != two["unseen"] or bool(one["box"]) != bool(two["box"]):
        return False
    return not one["box"] or all(abs(one["box"][side] - two["box"][side]) < 0.004 for side in one["box"])


async def snapshot(page, element=None, scroll=False):
    """A JPEG of the window, and the outline box of element (or None)."""
    picture, box, _ = await look_and_snap(page, element, scroll)
    return picture, box
