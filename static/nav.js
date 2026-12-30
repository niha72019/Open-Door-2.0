// The bar at the top of every page: the folding menu, and which section you are in.
{
  const nav = document.getElementById("nav"), button = document.getElementById("menu-button");
  const links = [...document.querySelectorAll("#menu a")];
  const isOpen = () => button.getAttribute("aria-expanded") === "true";
  const fold = open => button.setAttribute("aria-expanded", String(open));

  button.onclick = () => fold(!isOpen());
  for (const link of links) link.addEventListener("click", () => fold(false));
  nav.addEventListener("keydown", event => {
    if (event.key !== "Escape" || !isOpen()) return;
    fold(false);
    button.focus();
  });
  nav.addEventListener("focusout", event => {
    if (event.relatedTarget && !nav.contains(event.relatedTarget)) fold(false);
  });
  document.addEventListener("click", event => { if (!nav.contains(event.target)) fold(false); });

  // A running test and its results sit below both cards, but belong to the one that started them.
  const sections = [...links.map(link => [link.hash.slice(1), link.hash.slice(1)]),
                    ...["run", "ending", "results"].map(id => [id, null])];

  function showWhere() {
    const line = nav.getBoundingClientRect().bottom + 40;
    const atEnd = scrollY > 0 && innerHeight + scrollY >= document.documentElement.scrollHeight - 2;
    let here = links[0].hash.slice(1), highest = -Infinity;
    for (const [id, name] of sections) {
      const part = document.getElementById(id);
      if (!part || part.hidden) continue;
      const {top} = part.getBoundingClientRect();
      if ((top > line && !atEnd) || top <= highest) continue;
      highest = top;
      here = name || (document.body.classList.contains("replay") ? "recorded" : "start");
    }
    for (const link of links) {
      if (link.hash.slice(1) === here) link.setAttribute("aria-current", "location");
      else link.removeAttribute("aria-current");
    }
  }

  if (document.getElementById("start")) {  // other pages have none of these sections
    let waiting = false;
    const soon = () => {
      if (waiting) return;
      waiting = true;
      requestAnimationFrame(() => { waiting = false; showWhere(); });
    };
    addEventListener("scroll", soon, {passive: true});
    new ResizeObserver(soon).observe(document.body);
    showWhere();
  }
}
