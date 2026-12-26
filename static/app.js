const $ = id => document.getElementById(id);
const speech = window.speechSynthesis;
const CODE_LIMIT = 8;

// The words that change with who the page is tested for.
const PERSONAS = {
  "screen-reader": {
    label: "Screen reader",
    log: "What a blind visitor hears",
    outline: "The pink outline shows where the keyboard is.",
  },
  "keyboard": {
    label: "Keyboard only",
    log: "Where the keyboard goes",
    outline: "The pink outline shows where the keyboard is.",
    verdict: ["A keyboard-only visitor could use this page", "A keyboard-only visitor would run into problems on this page"],
    none: "Everything clickable could be reached with Tab, each item showed where the keyboard was, " +
      "nothing trapped the keyboard, and the order followed the page.",
  },
  "low-vision": {
    label: "Low vision",
    log: "What Open Door is checking",
    outline: "The pink outline shows the problem described in the step.",
    verdict: ["A visitor with low vision could read this page", "A visitor with low vision would struggle to read this page"],
    none: "All the text we could measure was dark enough, nothing made the page scroll sideways, " +
      "and no text was cut off or overlapping.",
  },
};
const personaOf = test => PERSONAS[test.persona] ? test.persona : "screen-reader";

let steps = [];
let testRunning = false;
let watching = false;

function make(tag, className, text) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text) el.textContent = text;
  return el;
}

function bringIntoView(el) {
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  el.scrollIntoView({behavior: still ? "auto" : "smooth", block: "start"});
}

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

function showAlert(message, field) {
  $("alert").textContent = message;
  for (const id of ["link", "html", "own-task"]) $(id).removeAttribute("aria-invalid");
  if (!field) return;
  $(field).setAttribute("aria-invalid", "true");
  $(field).focus();
}

$("try-broken").onclick = () => chooseSite("broken");
$("try-fixed").onclick = () => chooseSite("fixed");
$("try-paste").onclick = () => chooseSite(site === "paste" ? "link" : "paste");
$("link").oninput = () => { if (site !== "link") chooseSite("link"); };
$("own-task").oninput = () => { $("task-own").checked = true; };

// ---- Listen button ----

let listening = false;
let nextLine = 0;
let utterance = null;  // Chrome can drop an utterance that nothing refers to

function stopListening() {
  listening = false;
  utterance = null;
  speech?.cancel();
  $("listen").textContent = "Listen";
  document.querySelector(".speaking")?.classList.remove("speaking");
}

function speakNext() {
  if (!listening || utterance) return;
  if (nextLine >= steps.length) {
    if (!testRunning) stopListening();
    return;
  }
  const row = $("steps").children[nextLine];
  const current = new SpeechSynthesisUtterance(steps[nextLine].heard.replaceAll("NO NAME", "no name"));
  current.lang = "en";
  utterance = current;
  nextLine += 1;
  row.classList.add("speaking");
  showInLog(row);
  current.onend = current.onerror = () => {
    row.classList.remove("speaking");
    if (utterance !== current) return;
    utterance = null;
    speakNext();
  };
  speech.speak(current);
}

$("listen").hidden = !speech;
$("listen").onclick = () => {
  if (listening) return stopListening();
  speech.cancel();
  listening = true;
  nextLine = 0;
  $("listen").textContent = "Stop listening";
  speakNext();
};

// ---- Live view ----
// Live tests and recordings go through the same player. Steps wait in a queue
// and are shown one at a time, at the pace of a recorded test.

const wait = time => new Promise(done => setTimeout(done, time));
const reducedMotion = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
const CALM_QUEUE = 3;  // steps that can wait before the live view speeds up
let player = null;  // the test on screen; starting another replaces it
let paused = false;

function setPaused(value) {
  paused = value;
  $("pause").textContent = paused ? "Play" : "Pause";
}

// Load a picture fully before it replaces the old one, so the view never flickers.
async function preload(src) {
  const picture = new Image();
  picture.src = src;
  try {
    await Promise.race([picture.decode(), wait(4000).then(() => Promise.reject(new Error("too slow")))]);
    return true;
  } catch {
    return false;
  }
}

function swapPicture(image, outline, src, step, number) {
  image.src = src;
  image.alt = step.alt || `The page after step ${number}`;
  image.hidden = false;
  outline.hidden = !step.box;
  if (step.box) for (const side of ["left", "top", "width", "height"]) outline.style[side] = `${step.box[side] * 100}%`;
}

async function showPicture(image, outline, folder, number) {
  const step = steps[number - 1];
  const src = `${folder}/${number}.jpg`;
  if (!step?.picture || !(await preload(src))) return false;
  swapPicture(image, outline, src, step, number);
  return true;
}

// scrollIntoView would also move the whole page.
function showInLog(row) {
  const log = $("log");
  const top = row.offsetTop - log.offsetTop - log.clientHeight + row.offsetHeight + 8;
  log.scrollTo({top, behavior: reducedMotion() ? "auto" : "smooth"});
}

// The log itself is silent. Screen readers hear its news at most every few
// seconds, with steps that arrived together summed up in one message.
const NEWS_GAP = 4000;
let news = {told: 0, last: 0, timer: null};

function tellSteps() {
  if (news.timer) return;
  news.timer = setTimeout(() => {
    news.timer = null;
    news.last = Date.now();
    const first = news.told + 1, last = steps.length;
    if (last < first) return;
    news.told = last;
    const latest = $("steps").children[last - 1].textContent;
    $("step-news").textContent = first === last ? latest : `Steps ${first} to ${last}. ${latest}`;
  }, Math.max(0, news.last + NEWS_GAP - Date.now()));
}

function quietNews() {
  clearTimeout(news.timer);
  news = {told: steps.length, last: 0, timer: null};
}

function showCounter(me) {
  // Recordings were all made with the AI, before tests had their own limit.
  const limit = "limit" in me.test ? me.test.limit : Number($("counter").dataset.max);
  const total = me.total || (limit && `up to ${limit}`);
  $("counter").textContent = !steps.length ? "Waiting for the first step…"
    : total ? `Step ${steps.length} of ${total}` : `Step ${steps.length}`;
}

// Adds steps to the log, and shows the picture of the last one that has one.
async function showSteps(me, list) {
  if (!list.length) return;
  const first = steps.length + 1;
  const pictured = list.findLastIndex(step => step.picture);
  const src = pictured >= 0 && `${me.test.pictures}/${first + pictured}.jpg`;
  const ready = src && await preload(src);
  if (player !== me) return;
  let row;
  for (const step of list) {
    steps.push(step);
    row = make("li", step.problem ? "problem" : "");
    const said = step.heard === undefined ? ` ${step.text}` : ` ${step.action}, heard “${step.heard}”`;
    row.append(make("b", "", `Step ${steps.length}:`), said);
    $("steps").append(row);
  }
  if (ready) {
    swapPicture($("screen"), $("outline"), src, list[pictured], first + pictured);
    $("screen-wait").hidden = true;
  }
  if (!listening) showInLog(row);
  showCounter(me);
  tellSteps();
  speakNext();
}

// How long a step stays on screen: as in a recording, longer for longer text.
function holdTime(me, step) {
  const time = 900 + 22 * (step.heard ?? step.text).length;
  if (!me.live) return time;
  if (me.final) return Math.min(time, 300);  // the test is over, so play out the rest quickly
  // A short queue keeps the usual pace. Past that, catch up gradually: the more
  // steps are waiting, the shorter each one stays.
  const behind = Math.max(0, me.queue.length - CALM_QUEUE);
  return Math.max(400, time / (1 + behind / 4));
}

function start(test, live) {
  const me = {test, live, queue: [], received: 0, final: null, skipping: false, total: null};
  player = me;
  setPaused(false);
  reset(test);
  quietNews();
  showCounter(me);
  play(me);
  return me;
}

async function play(me) {
  testRunning = true;
  if (!me.live) await wait(1200);
  const hurry = () => me.live && me.final;
  while (player === me) {
    if (me.skipping) {
      await showSteps(me, me.queue.splice(0));
      if (me.final) break;
    } else if (me.queue.length && !paused) {
      const step = me.queue.shift();
      await showSteps(me, [step]);
      const shownAt = Date.now();
      // With Listen on, each step also waits for the voice, until the test is over.
      while (player === me && !me.skipping &&
             (paused || (utterance && !hurry()) || Date.now() < shownAt + holdTime(me, step))) await wait(100);
      continue;
    } else if (me.final && !me.queue.length) {
      break;
    }
    await wait(100);
  }
  if (player !== me) return;
  testRunning = false;
  quietNews();
  await showEnd(me.final);
  speakNext();
}

function reset(test) {
  stopListening();
  steps = [];
  $("steps").replaceChildren();
  $("problem-list").replaceChildren();
  const recorded = Boolean(test.recorded_on);
  document.body.classList.toggle("replay", recorded);
  $("playback").hidden = false;  // Skip works for live tests too
  $("pause").hidden = !recorded;
  const who = personaOf(test);
  for (const badge of document.querySelectorAll(".badge")) badge.textContent = `Recorded test: ${PERSONAS[who].label}`;
  $("hear-title").textContent = PERSONAS[who].log;
  $("outline-note").textContent = PERSONAS[who].outline;
  $("listen").hidden = !speech || who !== "screen-reader";
  $("run-title").textContent = recorded ? test.title : `Testing: ${test.title}`;
  $("run-task").textContent = `${who === "screen-reader" ? "Task" : "Check"}: ${test.task}` +
    (recorded ? `. Recorded on ${test.recorded_on}, and no AI is running now.` : "");
  $("screen").hidden = $("outline").hidden = true;
  $("screen-wait").hidden = false;
  $("screen-wait").textContent = "Opening the website…";
  $("results").hidden = true;
  const askHadFocus = $("ask").contains(document.activeElement) || document.activeElement === $("ask-pinned");
  setupAsk(null);
  $("run").hidden = false;
  if (askHadFocus) $("run-title").focus({preventScroll: true});
  const mine = !recorded && test.running && Boolean(stopKey(test));
  $("stop").hidden = !mine;
  $("stop").textContent = "Stop test";
  $("stop").removeAttribute("aria-disabled");
  $("status").textContent = `${recorded ? `Recorded ${PERSONAS[who].label.toLowerCase()} test` : "Test"} started. ` +
    `${$("run-title").textContent}` +
    (mine ? ". To end it early, use the Stop test button." : "");
  bringIntoView($("run"));
}

// ---- Results ----

function shorten(text) {
  return text.length > 900 ? text.slice(0, 900) + " … (shortened)" : text;
}

function codeBox(className, text, other) {
  const shortest = Math.min(text.length, other.length);
  let start = 0;
  while (start < shortest && text[start] === other[start]) start++;
  let end = 0;
  while (end < shortest - start && text.at(-1 - end) === other.at(-1 - end)) end++;
  const changed = text.slice(start, text.length - end);
  const box = make("pre", className);
  const code = make("code");
  code.append(text.slice(0, start), changed ? make("mark", "", changed) : "", text.slice(text.length - end));
  box.append(code);
  return box;
}

function codeSection(group) {
  const section = make("div", "code");
  const button = make("button", "secondary", "Show code");
  const panel = make("div");
  button.type = "button";
  panel.id = `code-${group.kind}`;
  panel.hidden = true;
  button.setAttribute("aria-controls", panel.id);
  button.setAttribute("aria-expanded", "false");
  button.setAttribute("aria-label", `Show code: ${group.title}`);
  button.onclick = () => {
    panel.hidden = !panel.hidden;
    button.textContent = panel.hidden ? "Show code" : "Hide code";
    button.setAttribute("aria-label", `${button.textContent}: ${group.title}`);
    button.setAttribute("aria-expanded", String(!panel.hidden));
  };
  panel.append(make("h4", "", "Before"), make("h4", "", "After"));
  for (const {html, fixed_html} of group.items.slice(0, CODE_LIMIT)) {
    const before = shorten(html), after = shorten(fixed_html);
    panel.append(codeBox("before", before, after), codeBox("after", after, before));
  }
  const more = group.items.length - CODE_LIMIT;
  if (more > 0) panel.append(make("p", "quiet", `And ${more} more like these.`));
  if (group.kind.endsWith("-name"))
    panel.append(make("p", "quiet", "Names are suggested from the page’s code, so check that each one is right."));
  section.append(button, panel);
  return section;
}

function advice(title, text, code) {
  const part = make("div");
  part.append(make("h4", "", title), make("p", "", text));
  if (code) {
    const box = make("pre", "after");
    box.append(make("code", "", code));
    part.append(box);
  }
  return part;
}

function whereFound(group) {
  const part = make("div", "where");
  const list = make("ul");
  for (const item of group.items.slice(0, CODE_LIMIT)) list.append(make("li", "", item.problem));
  part.append(make("h4", "", "Where we found it"), list);
  const more = group.items.length - CODE_LIMIT;
  if (more > 0) part.append(make("p", "quiet", `And ${more} more like these.`));
  return part;
}

function showProblems(groups, isWebsite, who) {
  const where = isWebsite ? "on the first page" : "on this page";
  if (!groups) {
    $("problems-title").textContent = "We couldn’t check this page’s code";
    $("problems-note").textContent = "The page took too long to check, so there is no problem list this time.";
    return;
  }
  $("problems-title").textContent = groups.length ? "What to fix" : "No problems found by the code check";
  const none = PERSONAS[who].none ||
    `We found no unnamed buttons, links or text boxes ${where}, and nothing that needs a mouse.`;
  $("problems-note").textContent = groups.length
    ? `Found ${where} by code, not by the AI.` : `${none} Other kinds of problems are still possible.`;
  for (const group of groups) {
    const item = make("li", "card");
    const parts = make("div", "advice");
    parts.append(advice("Why this matters", group.why), advice("How to fix it", group.how, group.fix_code));
    item.append(make("h3", "", group.title), parts);
    if (who !== "screen-reader") item.append(whereFound(group));
    const coded = group.items.filter(found => found.html && found.fixed_html);
    if (coded.length) item.append(codeSection({...group, items: coded}));
    $("problem-list").append(item);
  }
}

function showStopped(test) {
  const count = `${steps.length} step${steps.length === 1 ? "" : "s"}`;
  $("run-title").textContent = "Test stopped";
  $("run-task").textContent = `${test.title}. Task: ${test.task}`;
  $("screen-wait").textContent = "The test was stopped before the first step.";
  $("counter").textContent = `Stopped after ${count}`;
  $("status").textContent = `Test stopped after ${count}.`;
  bringIntoView($("run"));
}

async function showEnd(test) {
  const me = player;
  // Hiding the buttons would drop the keyboard back to the top of the page.
  if ([$("stop"), $("skip"), $("pause")].includes(document.activeElement)) $("run-title").focus({preventScroll: true});
  $("stop").hidden = $("playback").hidden = true;
  if (test.stopped) return showStopped(test);
  if (test.error) {
    $("screen-wait").textContent = "The test stopped.";
    $("run").hidden = !steps.length;
    showAlert(test.error);
    bringIntoView($("start"));
    return;
  }
  showAlert("");
  const {done, ended, story, key_step, key_step_is_alert, groups, checked_by, note} = test.report;
  const who = personaOf(test);
  const result = `blind visitor ${done ? "could" : "could not"} finish this task`;
  let verdict = test.real_site ? `The AI reports that a ${result}` : `A ${result}`;
  if (who !== "screen-reader") verdict = PERSONAS[who].verdict[done ? 0 : 1];
  const limits = {steps: "our step limit", time: "our 3-minute limit"};
  const limit = !done && !checked_by && limits[ended]
    ? `It stopped at ${limits[ended]}, so more time might have helped. ` : "";
  const source = checked_by || (test.real_site
    ? `${test.site === "paste" ? "On your own page" : "On a real website"} we can’t confirm the result with code, so treat it as the AI’s opinion.`
    : "Confirmed by code: we checked whether the example page received the request.");
  $("verdict").textContent = verdict;
  $("verdict-card").classList.toggle("done", done);
  $("story").textContent = story;
  $("checked-by").textContent = limit + source + (note ? ` ${note}` : "");
  $("counter").textContent = `${steps.length} steps in total`;
  const pictured = steps.length > 0 && await showPicture($("key-screen"), $("key-outline"), test.pictures, key_step);
  if (player !== me) return;
  $("key-figure").hidden = !pictured;
  if (pictured && who === "screen-reader") {
    const label = done ? "Where it finished" : key_step_is_alert ? "Where it got stuck" : "Where it stopped";
    $("key-caption").textContent = `${label}, step ${key_step}: heard “${steps[key_step - 1].heard}”`;
  } else if (pictured && test.report.key_label) {
    $("key-caption").textContent = `${test.report.key_label}, step ${key_step}`;
  } else if (pictured) {
    const label = key_step_is_alert ? "The first problem" : "The last step";
    $("key-caption").textContent = `${label}, step ${key_step}: ${steps[key_step - 1].text}`;
  }
  showProblems(groups, test.real_site && test.site !== "paste", who);
  $("results").hidden = false;
  $("status").textContent = `${test.recorded_on ? "Recorded test" : "Test"} finished. ${verdict}. The results are below.`;
  $("playback").hidden = true;
  if (test.recorded && !test.real_site) {
    $(`watch-${who}-${test.site}`).hidden = $(`watch-row-${who}`).hidden = $("watch-note").hidden = false;
    $("watch-none").hidden = true;
  }
  setupAsk(test.report_key);
  bringIntoView($("results"));
}

// ---- Asking about the report ----
// Answers come from the server, which sends the AI this report and nothing else.

// The panel sits beside the report on wide screens, where both can be used. On
// small screens it covers the report, so it is modal: Tab can't go behind it.
const askBeside = matchMedia("(min-width: 900px)");
let askOpener = null;  // the button that opened the panel, which gets the keyboard back

// Making room for the panel rewraps the report, so hold the reader's place in it.
function keepPlace(change) {
  const parts = [...document.querySelectorAll("#verdict-card, #problems-title, #problem-list > li")];
  const anchor = parts.find(part => part.getBoundingClientRect().bottom > 0);
  const before = anchor?.getBoundingClientRect().top;
  change();
  if (anchor) scrollBy({top: anchor.getBoundingClientRect().top - before, behavior: "instant"});
}

function placeAsk() {
  keepPlace(() => {
    document.body.classList.toggle("asking", askBeside.matches);
    $("ask-pinned").hidden = true;
    if (askBeside.matches) $("ask").show();
    else $("ask").showModal();
  });
}

function openAsk(event) {
  if (!$("ask").open) {
    askOpener = event.currentTarget;
    placeAsk();
    $("chat-log").scrollTop = $("chat-log").scrollHeight;
  }
  $("question").focus({preventScroll: true});
}

function closeAsk() {
  if (!$("ask").open) return;
  keepPlace(() => {
    $("ask").close();
    document.body.classList.remove("asking");
    $("ask-pinned").hidden = !askKey;
  });
  askOpener.focus();  // does nothing if a new test has just hidden the button
}

$("ask-open").onclick = $("ask-pinned").onclick = openAsk;
$("ask-close").onclick = closeAsk;
document.addEventListener("keydown", event => {
  if (event.key !== "Escape" || event.isComposing || !$("ask").open) return;
  event.preventDefault();
  closeAsk();
});
// Phones can ask a modal dialog to close without an Esc key, such as with Back.
$("ask").addEventListener("cancel", event => {
  event.preventDefault();
  closeAsk();
});
// Turning a phone or zooming can cross the line between beside and covering.
askBeside.addEventListener("change", () => {
  if (!$("ask").open) return;
  const focused = document.activeElement;
  $("ask").close();
  placeAsk();
  ($("ask").contains(focused) || askBeside.matches ? focused : $("question")).focus({preventScroll: true});
});

let askKey = null;  // which report the chat is about
let askLeft = 0;
let askBusy = false;

function chatEntry(className, who, text) {
  const item = make("li", className);
  item.append(make("b", "", who), text);
  $("chat").append(item);
  return item;
}

// Scrolls the chat only, so the report beside it stays where it is.
function showEntry(item) {
  const log = $("chat-log");
  log.scrollTo({top: item.offsetTop - log.offsetTop, behavior: reducedMotion() ? "auto" : "smooth"});
}

function askAlert(message) {
  $("ask-alert").textContent = message;
}

// aria-disabled, unlike disabled, keeps the keyboard where it is.
function showAskState() {
  $("ask-left").textContent = askLeft > 0
    ? `${askLeft} question${askLeft === 1 ? "" : "s"} left for this report.`
    : "You’ve used all the questions for this report.";
  for (const control of [$("ask-send"), ...$("quick").children])
    control.setAttribute("aria-disabled", String(askBusy || askLeft <= 0));
  $("question").readOnly = askLeft <= 0;
}

async function setupAsk(key) {
  askKey = key;
  askBusy = false;
  $("chat").replaceChildren();
  $("quick").replaceChildren();
  $("question").value = "";
  askAlert("");
  $("ask-open").hidden = $("ask-pinned").hidden = true;
  document.body.classList.toggle("has-report", Boolean(key));
  closeAsk();
  if (!key) return;
  try {
    const reply = await fetch(`/ask?report=${encodeURIComponent(key)}`);
    const chat = await reply.json();
    if (askKey !== key || !reply.ok) return;
    for (const question of chat.quick) {
      const button = make("button", "secondary", question);
      button.type = "button";
      button.onclick = () => askQuestion(question, false);
      $("quick").append(button);
    }
    for (const {question, answer} of chat.history) {
      chatEntry("question", "You asked:", question);
      chatEntry("answer", "Answer:", answer);
    }
    askLeft = chat.left;
    showAskState();
    $("ask-open").hidden = $("ask-pinned").hidden = false;
  } catch {}  // without the chat, the results are still complete
}

async function askQuestion(text, typed) {
  if (askBusy) return;
  if (askLeft <= 0) return askAlert("You’ve used all the questions for this report.");
  const question = text.trim();
  if (!question) {
    askAlert("Type a question, or choose one of the quick questions.");
    return $("question").focus();
  }
  const key = askKey;
  askAlert("");
  askBusy = true;
  showAskState();
  const asked = chatEntry("question", "You asked:", question);
  const waiting = chatEntry("answer waiting", "Answer:", "Thinking…");
  showEntry(asked);
  $("ask-news").textContent = "Asking the AI. The answer will be read out when it arrives.";
  let reply = null, data;
  try {
    reply = await fetch("/ask", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({report: key, question}),
    });
    data = await reply.json();
  } catch {
    data = {message: "Open Door is not answering. Check that app.py is still running."};
  }
  if (askKey !== key) return;
  askBusy = false;
  if ("left" in data) askLeft = data.left;
  if (reply?.ok) {
    waiting.className = "answer";
    waiting.replaceChildren(make("b", "", "Answer:"), data.answer);
    showEntry(asked);
    if (typed) $("question").value = "";
    $("ask-news").textContent = `Answer: ${data.answer}`;
  } else {
    asked.remove();  // it wasn't counted, so it leaves no trace
    waiting.remove();
    $("ask-news").textContent = "";
    askAlert(data.message);
  }
  showAskState();
}

$("ask-form").onsubmit = event => {
  event.preventDefault();
  askQuestion($("question").value, true);
};

// ---- Running a test ----

// Kept for this tab, so the Stop button survives a reload.
function stopKey(test) {
  const saved = JSON.parse(sessionStorage.getItem("stop") || "{}");
  return saved.id === test.id ? saved.key : null;
}

$("stop").onclick = async () => {
  if ($("stop").getAttribute("aria-disabled")) return;
  // aria-disabled, unlike disabled, keeps the keyboard on the button.
  $("stop").setAttribute("aria-disabled", "true");
  $("stop").textContent = "Stopping…";
  $("status").textContent = "Stopping after the current step.";
  const {key} = JSON.parse(sessionStorage.getItem("stop"));
  let problem = "Open Door is not answering, so the test was not stopped.";
  try {
    const reply = await fetch("/stop", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({stop_key: key}),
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
      const test = await (await fetch("/status")).json();
      failures = 0;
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
        const lost = "Lost contact with Open Door. Check that app.py is still running.";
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
  if (document.activeElement === $("stop")) $("skip").focus({preventScroll: true});
  $("stop").hidden = true;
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
      body: JSON.stringify({site, persona, link: $("link").value, html, task}),
    });
    const {message, field, id, stop_key} = await reply.json();
    if (reply.ok) {
      sessionStorage.setItem("stop", JSON.stringify({id, key: stop_key}));
      return watch();
    }
    showAlert(message, field);
  } catch {
    showAlert("Open Door is not answering. Check that app.py is still running.");
  }
};

// ---- Watching a recorded test ----

let playback = 0;  // changes when a recording still loading should give way to something newer

async function replay(example, who) {
  if (watching) return showAlert("A test is already running");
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
  const me = start(test, false);
  me.total = test.steps.length;
  me.queue.push(...test.steps);
  me.final = test;
}

for (const button of document.querySelectorAll(".watch-row button"))
  button.onclick = () => replay(button.dataset.site, button.dataset.persona);
$("pause").onclick = () => setPaused(!paused);
$("skip").onclick = () => { if (player) player.skipping = true; };

// Reloading the page, or opening a second tab, rejoins a test in progress.
fetch("/status").then(reply => reply.json()).then(test => { if (test.running) watch(); }).catch(() => {});
