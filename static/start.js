// The home page: choosing what to test, running it, and watching recorded tests.

// ---- Choosing a website and a task ----

let site = "link";
let persona = "screen-reader";

// Only the AI needs a task. The other visitors are checked in the same way on every page.
function showTasks() {
  const ai = persona === "screen-reader";
  const example = site === "broken" || site === "fixed";
  $("example-tasks").hidden = !ai || !example;
  $("site-tasks").hidden = !ai || example;
}

function chooseSite(choice) {
  site = choice;
  $("try-broken").setAttribute("aria-pressed", choice === "broken");
  $("try-fixed").setAttribute("aria-pressed", choice === "fixed");
  $("try-paste").setAttribute("aria-expanded", choice === "paste");
  $("paste").hidden = choice !== "paste";
  showTasks();
  if (choice !== "link") $("link").value = "";
  if (choice === "paste") $("save").checked = false;  // saving a pasted page has to be a fresh choice
  showSaveWarning();
  showAlert("");
}

for (const option of document.querySelectorAll("[name=persona]")) {
  option.onchange = () => {
    persona = option.value;
    showTasks();
  };
}
persona = document.querySelector("[name=persona]:checked").value;  // kept by the browser on reload
showTasks();

function showSaveWarning() {
  $("save-warning").textContent = site === "paste" && $("save").checked
    ? t("Warning: anyone with the link will be able to see your pasted page. Don’t save it if anything on it is private.") : "";
}

$("save").onchange = showSaveWarning;
$("try-broken").onclick = () => chooseSite("broken");
$("try-fixed").onclick = () => chooseSite("fixed");
$("try-paste").onclick = () => chooseSite(site === "paste" ? "link" : "paste");
$("link").oninput = () => { if (site !== "link") chooseSite("link"); };
$("own-task").oninput = () => { $("task-own").checked = true; };

// ---- Running a test ----

let watching = false;

// The secret key of this tab's own test. Only this key lets a page see a running test or
// stop it. It is kept for this tab, so it survives a reload.
const myTest = () => JSON.parse(sessionStorage.getItem("test") || "{}");

async function getStatus() {
  const {id = 0, key = ""} = myTest();
  return (await fetch(api(`/status?id=${id}`), {headers: {"X-Test-Key": key}})).json();
}

$("stop").onclick = async () => {
  if ($("stop").getAttribute("aria-disabled")) return;
  // aria-disabled, unlike disabled, keeps the keyboard on the button.
  $("stop").setAttribute("aria-disabled", "true");
  $("stop").textContent = t("Stopping…");
  $("status").textContent = t("Stopping after the current step.");
  let problem = t("Open Door is not answering, so the test was not stopped.");
  try {
    const reply = await fetch(api("/stop"), {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({stop_key: myTest().key}),
    });
    if (reply.ok) return;
    problem = (await reply.json()).message;
  } catch {}
  $("stop").removeAttribute("aria-disabled");
  $("stop").textContent = t("Stop test");
  $("status").textContent = "";
  showAlert(problem);
};

// Asks for the test's progress twice a second and queues any new steps.
async function watch() {
  if (watching) return;
  watching = true;
  playback++;  // a recording that is still loading gives way
  let me = null, failures = 0;
  while (true) {
    try {
      const test = await getStatus();
      failures = 0;
      if (!test.mine) {  // the server was restarted, so it has forgotten this test
        const gone = t("This test is no longer available. Please start it again.");
        if (me) finishLive(me, {error: gone});
        else showAlert(gone);
        break;
      }
      if (!me || test.id !== me.test.id) me = start(test, true);
      me.test = test;
      me.queue.push(...test.steps.slice(me.received));
      me.received = test.steps.length;
      if (!test.running) {
        finishLive(me, test);
        break;
      }
    } catch (error) {
      console.error(error);
      if (++failures === 5) {
        const lost = t("Lost contact with Open Door. Check that app.py is still running.");
        if (me) finishLive(me, {error: lost});
        else showAlert(lost);
        break;
      }
    }
    await wait(500);
  }
  watching = false;
}

// The steps still queued play out quickly, then the results appear.
function finishLive(me, test) {
  me.final = test;
  const hadFocus = document.activeElement === $("stop");
  $("playback").hidden = !me.queue.length;  // Skip is only useful while steps are waiting
  $("stop").hidden = true;
  if (hadFocus) $(me.queue.length ? "skip" : "run-title").focus({preventScroll: true});
  $("status").textContent = "";  // it still mentioned the Stop button
}

$("start").onsubmit = async event => {
  event.preventDefault();
  showAlert("");
  const html = site === "paste" ? $("html").value : undefined;
  const limit = Number($("html").dataset.limit);
  if (html && new Blob([html]).size > limit)
    return showAlert(t("That page is too big. The most you can paste is {n} KB.", {n: limit / 1000}), "html");
  const chosen = document.querySelector("[name=task]:checked");
  const task = chosen.id === "task-own" ? $("own-task").value : chosen.value;
  try {
    const reply = await fetch(api("/test"), {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({site, persona, link: $("link").value, html, task, save: $("save").checked}),
    });
    const {message, field, id, stop_key} = await reply.json();
    if (reply.ok) {
      sessionStorage.setItem("test", JSON.stringify({id, key: stop_key}));
      showBusy("");
      return watch();
    }
    if (reply.status === 409) return waitForOther();
    showAlert(message, field);
  } catch {
    showAlert(t("Open Door is not answering. Check that app.py is still running."));
  }
};

// ---- When someone else's test is running ----
// Nothing about it is shown, because it belongs to them.

let waitingForOther = false;

function showBusy(message) {
  if ($("busy").textContent !== message) $("busy").textContent = message;
}

async function waitForOther() {
  showBusy(t("A test is running. You can start yours when it finishes."));
  if (waitingForOther) return;
  waitingForOther = true;
  while (!watching) {
    await wait(4000);
    try {
      if (watching || (await getStatus()).running) continue;
      showBusy(t("The other test has finished. You can start yours now."));
      break;
    } catch {}
  }
  waitingForOther = false;
}

// ---- Watching a recorded test ----

let playback = 0;  // changes when a recording still loading should give way to something newer

async function replay(example, who, still = false) {
  if (watching) return showAlert(t("A test is running. You can start yours when it finishes."));
  showAlert("");
  const asked = ++playback;
  let test;
  try {
    const reply = await fetch(api(`/recording/${example}/${who}`));
    test = await reply.json();
    if (!reply.ok) return showAlert(test.message);
  } catch {
    return showAlert(t("Open Door is not answering. Check that app.py is still running."));
  }
  if (asked !== playback) return;
  playAgain({...test, demo: [example, who]}, still);
}

for (const button of document.querySelectorAll(".watch-row button"))
  button.onclick = () => replay(button.dataset.site, button.dataset.persona);

// ---- Changing the language, or reloading ----
// Changing the language loads the page again, so keep what is on it.

const FIELDS = ["link", "html", "own-task"];

for (const link of document.querySelectorAll(".languages a")) {
  link.addEventListener("click", () => {
    const kept = {site, persona, save: $("save").checked, fields: {},
      task: document.querySelector("[name=task]:checked").id,
      demo: player?.test.demo, mine: Boolean(player && !player.test.demo)};
    for (const id of FIELDS) kept.fields[id] = $(id).value;
    try {
      sessionStorage.setItem("kept", JSON.stringify(kept));
    } catch {}  // no room, so the page starts empty
  });
}

async function pickUp() {
  const kept = JSON.parse(sessionStorage.getItem("kept") || "null");
  sessionStorage.removeItem("kept");
  if (kept) {
    chooseSite(kept.site);
    $(`persona-${kept.persona}`).checked = true;
    persona = kept.persona;
    for (const id of FIELDS) $(id).value = kept.fields[id];
    $(kept.task).checked = true;
    $("save").checked = kept.save;
    showSaveWarning();
    showTasks();
  }
  const test = await getStatus();
  if (test.mine && test.running) return watch();
  if (test.running) waitForOther();
  if (kept?.demo) return replay(...kept.demo, true);
  if (kept?.mine && test.mine) test.report ? playAgain(test, true) : test.error && showAlert(test.error);
}

pickUp().catch(() => {});
