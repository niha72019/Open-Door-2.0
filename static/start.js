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
    ? "Warning: anyone with the link will be able to see your pasted page. Don’t save it if anything on it is private." : "";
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
  return (await fetch(`/status?id=${id}`, {headers: {"X-Test-Key": key}})).json();
}

$("stop").onclick = async () => {
  if ($("stop").getAttribute("aria-disabled")) return;
  // aria-disabled, unlike disabled, keeps the keyboard on the button.
  $("stop").setAttribute("aria-disabled", "true");
  $("stop").textContent = "Stopping…";
  $("status").textContent = "Stopping after the current step.";
  let problem = "Open Door is not answering, so the test was not stopped.";
  try {
    const reply = await fetch("/stop", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({stop_key: myTest().key}),
    });
    if (reply.ok) return;
    problem = (await reply.json()).message;
  } catch {}
  $("stop").removeAttribute("aria-disabled");
  $("stop").textContent = "Stop test";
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
        const gone = {kind: "lost", title: "Open Door was restarted", next: "Start the test again.",
          text: "The restart ended your test, so there are no results. This says nothing about the website."};
        if (me) finishLive(me, {ending: gone});
        else showAlert(`${gone.title}. ${gone.text} ${gone.next}`);
        break;
      }
      if (!me || test.id !== me.test.id) me = start(test, true);
      me.test = test;
      me.queue.push(...test.steps.slice(me.received));
      me.received = test.steps.length;
      showWaiting(me);
      if (!test.running) {
        finishLive(me, test);
        break;
      }
    } catch (error) {
      console.error(error);
      if (++failures === 5) {
        const lost = {kind: "lost", title: "We lost contact with Open Door", next: "Check your internet connection and that " +
          "app.py is still running, then load this page again. If the test is still going, you’ll see it here.",
          text: "This page stopped getting news of your test, so it can’t show the results."};
        if (me) finishLive(me, {ending: lost});
        else showAlert(`${lost.title}. ${lost.next}`);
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
  showWaiting(me);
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
    return showAlert(`That page is too big. The most you can paste is ${limit / 1000} KB.`, "html");
  const chosen = document.querySelector("[name=task]:checked");
  const task = chosen.id === "task-own" ? $("own-task").value : chosen.value;
  try {
    const reply = await fetch("/test", {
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
    showAlert("Open Door is not answering. Check that app.py is still running.");
  }
};

// ---- When someone else's test is running ----
// Nothing about it is shown, because it belongs to them.

let waitingForOther = false;

function showBusy(message) {
  if ($("busy").textContent !== message) $("busy").textContent = message;
}

async function waitForOther() {
  showBusy("A test is running. You can start yours when it finishes.");
  if (waitingForOther) return;
  waitingForOther = true;
  while (!watching) {
    await wait(4000);
    try {
      if (watching || (await getStatus()).running) continue;
      showBusy("The other test has finished. You can start yours now.");
      break;
    } catch {}
  }
  waitingForOther = false;
}

// ---- Watching a recorded test ----

let playback = 0;  // changes when a recording still loading should give way to something newer

async function replay(example, who) {
  if (watching) return showAlert("A test is running. You can start yours when it finishes.");
  showAlert("");
  const asked = ++playback;
  let test;
  try {
    const reply = await fetch(`/recording/${example}/${who}`);
    test = await reply.json();
    if (!reply.ok) return showAlert(test.message);
  } catch {
    return showAlert("Open Door is not answering. Check that app.py is still running.");
  }
  if (asked !== playback) return;
  playAgain(test);
}

for (const button of document.querySelectorAll(".watch-row button"))
  button.onclick = () => replay(button.dataset.site, button.dataset.persona);

// ---- For developers ----

// The words typed for the folder become part of the workflow, so only a plain folder name will do.
function chosenPages() {
  if ($("where-anywhere").checked) return {pattern: "**/*.html", news: "Open Door will check every .html page in your project."};
  const folder = $("folder").value.trim().replaceAll("\\", "/").replace(/^(\.?\/)+/, "").replace(/\/+$/, "");
  if (!folder) return {error: "Type the folder’s name, such as docs."};
  if (/\.html?$/i.test(folder)) return {error: "That looks like a page. Type the name of the folder it is in."};
  if (/[^\p{L}\p{M}\p{N} ._\/@+-]/u.test(folder) || folder.split("/").some(part => !part.trim() || part === ".."))
    return {error: "Type just the folder’s name, such as docs, or docs/pages for a folder inside another."};
  return {pattern: `${folder}/**/*.html`,
    news: `Open Door will check every .html page in “${folder}” and the folders inside it. Capital letters must match.`};
}

function showWorkflow() {
  const {pattern, news, error} = chosenPages();
  const code = $("workflow").firstElementChild;
  code.textContent = code.textContent.replace(/files: .*/, () => `files: "${pattern || "your-folder/**/*.html"}"`);
  $("where-news").textContent = news || error;
  $("copy-news").textContent = "";
  $("folder").removeAttribute("aria-invalid");
}

for (const option of document.querySelectorAll("[name=where]")) option.onchange = showWorkflow;
$("folder").oninput = () => {
  $("where-folder").checked = true;
  showWorkflow();
};
showWorkflow();  // the browser keeps the choice on reload

$("copy-workflow").onclick = async () => {
  if (chosenPages().error) {
    $("copy-news").textContent = "Not copied yet: the folder’s name is needed first.";
    $("folder").setAttribute("aria-invalid", "true");
    return $("folder").focus();
  }
  try {
    await navigator.clipboard.writeText($("workflow").textContent);
    $("copy-news").textContent = "Copied.";
  } catch {
    getSelection().selectAllChildren($("workflow"));
    $("copy-news").textContent = "Couldn’t copy by itself. The lines are selected, so press Ctrl+C.";
  }
};

// ---- Reloading the page during a test ----

async function pickUp() {
  const test = await getStatus();
  if (test.mine && test.running) return watch();
  if (test.running) waitForOther();
}

pickUp().catch(() => {});
