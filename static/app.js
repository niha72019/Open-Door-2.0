const $ = id => document.getElementById(id);
const speech = window.speechSynthesis;
const CODE_LIMIT = 8;

const WORDS = JSON.parse($("words").textContent);
const LANG = document.documentElement.lang;

// The text in the chosen language, with its {gaps} filled in.
function t(text, values = {}) {
  return (WORDS[text] || text).replace(/\{(\w+)\}/g, (gap, name) => name in values ? values[name] : gap);
}

// Every request says which language to answer in, so two tabs can differ.
const api = path => `${path}${path.includes("?") ? "&" : "?"}lang=${LANG}`;

// The words that change with who the page is tested for.
const PERSONAS = {
  "screen-reader": {log: "What a blind visitor hears", outline: "The pink outline shows where the keyboard is."},
  "keyboard": {log: "Where the keyboard goes", outline: "The pink outline shows where the keyboard is."},
  "low-vision": {log: "What Open Door is checking", outline: "The pink outline shows the problem described in the step."},
};

let steps = [];
let testRunning = false;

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

function showAlert(message, field) {
  if (!$("alert")) return;  // a saved report has no form
  $("alert").textContent = message;
  for (const id of ["link", "html", "own-task"]) $(id).removeAttribute("aria-invalid");
  if (!field) return;
  $(field).setAttribute("aria-invalid", "true");
  $(field).focus();
}

// ---- Listen button ----

let listening = false;
let nextLine = 0;
let utterance = null;  // Chrome can drop an utterance that nothing refers to

function stopListening() {
  listening = false;
  utterance = null;
  speech?.cancel();
  $("listen").textContent = t("Listen");
  document.querySelector(".speaking")?.classList.remove("speaking");
}

function speakNext() {
  if (!listening || utterance) return;
  if (nextLine >= steps.length) {
    if (!testRunning) stopListening();
    return;
  }
  const row = $("steps").children[nextLine];
  const {spoken, spoken_en} = steps[nextLine];
  // A computer without a Hindi voice would stay silent, so it reads the English instead.
  const hindi = LANG === "hi" && speech.getVoices().find(voice => voice.lang.startsWith("hi"));
  const current = new SpeechSynthesisUtterance(hindi ? spoken : spoken_en.replaceAll("NO NAME", "no name"));
  current.lang = hindi ? hindi.lang : "en";
  if (hindi) current.voice = hindi;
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
speech?.getVoices();  // the first call only starts loading them
$("listen").onclick = () => {
  if (listening) return stopListening();
  speech.cancel();
  listening = true;
  nextLine = 0;
  $("listen").textContent = t("Stop listening");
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
  $("pause").textContent = t(paused ? "Play" : "Pause");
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
  image.alt = step.alt;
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
    $("step-news").textContent = first === last ? latest : t("Steps {n} to {m}. {latest}", {n: first, m: last, latest});
  }, Math.max(0, news.last + NEWS_GAP - Date.now()));
}

function quietNews() {
  clearTimeout(news.timer);
  news = {told: steps.length, last: 0, timer: null};
}

function showCounter(me) {
  const {limit} = me.test, n = steps.length;
  $("counter").textContent = !n ? t("Waiting for the first step…")
    : me.total ? t("Step {n} of {m}", {n, m: me.total})
    : limit ? t("Step {n} of up to {m}", {n, m: limit}) : t("Step {n}", {n});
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
    row.append(make("b", "", t("Step {n}:", {n: steps.length})), ` ${step.line}`);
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
  const time = 900 + 22 * (step.spoken_en ?? step.line).length;
  if (!me.live) return time;
  if (me.final) return Math.min(time, 300);  // the test is over, so play out the rest quickly
  // A short queue keeps the usual pace. Past that, catch up gradually: the more
  // steps are waiting, the shorter each one stays.
  const behind = Math.max(0, me.queue.length - CALM_QUEUE);
  return Math.max(400, time / (1 + behind / 4));
}

// still: show a finished test at once, without playing it or moving the page
function start(test, live, still = false) {
  const me = {test, live, still, queue: [], received: 0, final: null, skipping: still, total: null};
  player = me;
  setPaused(false);
  reset(test, live, still);
  quietNews();
  showCounter(me);
  play(me);
  return me;
}

async function play(me) {
  testRunning = true;
  if (!me.live && !me.still) await wait(1200);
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
  await showEnd(me.final, me.still);
  speakNext();
}

function reset(test, live, still) {
  stopListening();
  steps = [];
  $("steps").replaceChildren();
  $("problem-list").replaceChildren();
  const recorded = Boolean(test.recorded_on);
  document.body.classList.toggle("replay", recorded);
  document.body.classList.remove("showing-results");
  $("again").hidden = true;
  $("playback").hidden = live || still;  // a live test shows Skip only once it has finished
  $("pause").hidden = !recorded;
  const words = PERSONAS[test.persona];
  for (const badge of document.querySelectorAll(".badge")) badge.textContent = t("Recorded test: {who}", {who: test.who});
  $("hear-title").textContent = t(words.log);
  $("outline-note").textContent = t(words.outline);
  $("listen").hidden = !speech || test.persona !== "screen-reader";
  $("run-title").textContent = recorded ? test.title : t("Testing: {title}", {title: test.title});
  $("run-task").textContent = t(test.persona === "screen-reader" ? "Task: {task}" : "Check: {task}", {task: test.task}) +
    (recorded ? `. ${t("Recorded on {date}, and no AI is running now.", {date: test.recorded_on})}` : "");
  $("screen").hidden = $("outline").hidden = true;
  $("screen-wait").hidden = false;
  $("screen-wait").textContent = t("Opening the website…");
  $("results").hidden = true;
  const askHadFocus = $("ask").contains(document.activeElement) || document.activeElement === $("ask-pinned");
  setupAsk(null);
  $("run").hidden = false;
  if (askHadFocus) $("run-title").focus({preventScroll: true});
  $("stop").hidden = !test.running;  // only whoever started a test ever sees it running
  $("stop").textContent = t("Stop test");
  $("stop").removeAttribute("aria-disabled");
  if (still) return;
  $("status").textContent = [t(recorded ? "Recorded test started." : "Test started."), $("run-title").textContent,
    test.running ? t("To end it early, use the Stop test button.") : ""].join(" ");
  bringIntoView($("run"));
}

// ---- Results ----

function shorten(text) {
  return text.length > 900 ? `${text.slice(0, 900)} … ${t("(shortened)")}` : text;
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
  box.lang = "en";
  box.translate = false;
  code.append(text.slice(0, start), changed ? make("mark", "", changed) : "", text.slice(text.length - end));
  box.append(code);
  return box;
}

function codeSection(group) {
  const section = make("div", "code");
  const button = make("button", "secondary", t("Show code"));
  const panel = make("div");
  button.type = "button";
  panel.id = `code-${group.kind}`;
  panel.hidden = true;
  button.setAttribute("aria-controls", panel.id);
  button.setAttribute("aria-expanded", "false");
  button.setAttribute("aria-label", `${t("Show code")}: ${group.title}`);
  button.onclick = () => {
    panel.hidden = !panel.hidden;
    button.textContent = t(panel.hidden ? "Show code" : "Hide code");
    button.setAttribute("aria-label", `${button.textContent}: ${group.title}`);
    button.setAttribute("aria-expanded", String(!panel.hidden));
  };
  panel.append(make("h4", "", t("Before")), make("h4", "", t("After")));
  for (const {html, fixed_html} of group.items.slice(0, CODE_LIMIT)) {
    const before = shorten(html), after = shorten(fixed_html);
    panel.append(codeBox("before", before, after), codeBox("after", after, before));
  }
  const more = group.items.length - CODE_LIMIT;
  if (more > 0) panel.append(make("p", "quiet", t("And {n} more like these.", {n: more})));
  if (group.kind.endsWith("-name"))
    panel.append(make("p", "quiet", t("Names are suggested from the page’s code, so check that each one is right.")));
  section.append(button, panel);
  return section;
}

function advice(title, text, code) {
  const part = make("div");
  part.append(make("h4", "", title), make("p", "", text));
  if (code) {
    const box = make("pre", "after");
    box.lang = "en";
    box.translate = false;
    box.append(make("code", "", code));
    part.append(box);
  }
  return part;
}

function whereFound(group) {
  const part = make("div", "where");
  const list = make("ul");
  for (const item of group.items.slice(0, CODE_LIMIT)) list.append(make("li", "", item.problem));
  part.append(make("h4", "", t("Where we found it")), list);
  const more = group.items.length - CODE_LIMIT;
  if (more > 0) part.append(make("p", "quiet", t("And {n} more like these.", {n: more})));
  return part;
}

function showProblems({groups, problems_title, problems_note}, who) {
  $("problems-title").textContent = problems_title;
  $("problems-note").textContent = problems_note;
  for (const group of groups) {
    const item = make("li", "card");
    const parts = make("div", "advice");
    parts.append(advice(t("Why this matters"), group.why), advice(t("How to fix it"), group.how, group.fix_code));
    item.append(make("h3", "", group.title), parts);
    if (who !== "screen-reader") item.append(whereFound(group));
    const coded = group.items.filter(found => found.html && found.fixed_html);
    if (coded.length) item.append(codeSection({...group, items: coded}));
    $("problem-list").append(item);
  }
}

function showStopped(test) {
  const stopped = t("Stopped after {n} steps", {n: steps.length});
  $("run-title").textContent = t("Test stopped");
  $("run-task").textContent = `${test.title}. ${t("Task: {task}", {task: test.task})}`;
  $("screen-wait").textContent = t("The test was stopped before the first step.");
  $("counter").textContent = stopped;
  $("status").textContent = stopped;
  bringIntoView($("run"));
}

async function showEnd(test, still) {
  const me = player;
  // Hiding the buttons would drop the keyboard back to the top of the page.
  if ([$("stop"), $("skip"), $("pause")].includes(document.activeElement)) $("run-title").focus({preventScroll: true});
  $("stop").hidden = $("playback").hidden = true;
  if (test.stopped) return showStopped(test);
  if (test.error) {
    $("screen-wait").textContent = t("The test stopped.");
    $("run").hidden = !steps.length;
    showAlert(test.error);
    bringIntoView($("start"));
    return;
  }
  showAlert("");
  const {report} = test;
  $("verdict").textContent = report.verdict;
  $("verdict-card").classList.toggle("done", report.done);
  $("story").textContent = report.story;
  $("checked-by").textContent = report.source;
  $("counter").textContent = t("{n} steps in total", {n: steps.length});
  const pictured = steps.length > 0 && await showPicture($("key-screen"), $("key-outline"), test.pictures, report.key_step);
  if (player !== me) return;
  $("key-figure").hidden = !pictured;
  $("key-caption").textContent = report.caption;
  showProblems(report, test.persona);
  $("print-about").textContent = [`${t("Website")}: ${test.title}`, `${t("Visitor")}: ${test.who}`, test.task,
    `${t("Date")}: ${test.recorded_on || new Date().toLocaleDateString(`${LANG}-IN`, {dateStyle: "long"})}`].join(" · ");
  $("results").hidden = false;
  $("again").hidden = false;
  document.body.classList.add("showing-results");
  showSaved(test);
  setupAsk(test.report_key);
  if (still) return;
  $("status").textContent = t("Test finished. {verdict}. The results are below.", {verdict: report.verdict});
  bringIntoView($("results"));
}

// Plays a finished test again from its first step.
function playAgain(test, still = false) {
  const me = start(test, false, still);
  me.total = test.steps.length;
  me.queue.push(...test.steps);
  me.final = test;
}

$("again").onclick = () => {
  $("run-title").focus({preventScroll: true});
  playAgain({...player.final, running: false});
};
$("pause").onclick = () => setPaused(!paused);
$("skip").onclick = () => { if (player) player.skipping = true; };

// The browser's own print window can save as PDF. The file is named after the page's title.
$("pdf").onclick = () => window.print();
let pageTitle = document.title;
addEventListener("beforeprint", () => {
  pageTitle = document.title;
  if (document.body.classList.contains("showing-results")) document.title = `Open Door - ${$("verdict").textContent}`;
});
addEventListener("afterprint", () => { document.title = pageTitle; });

// ---- Saved tests ----
// The delete key stays in this browser. It is never part of the link.

const DELETE_KEY = "open-door-delete-";
let savedId = null;

function savedNews(message) {
  $("saved-news").textContent = message;
}

function showSaved(test) {
  savedId = test.saved?.id || null;
  savedNews(test.save_error || "");
  $("saved").hidden = !savedId && !test.save_error;
  $("saved-until").hidden = $("saved-place").hidden = $("saved-actions").hidden = !savedId;
  if (!savedId) return;
  if (test.saved.delete_key) localStorage.setItem(DELETE_KEY + savedId, test.saved.delete_key);
  const address = `${location.origin}/report/${savedId}`;
  $("saved-link").href = $("saved-link").textContent = LANG === "en" ? address : `${address}?lang=${LANG}`;
  $("saved-until").textContent = t("Anyone with this link can see the test. It will be deleted on {date}.", {date: test.saved.until});
  $("get-replay").href = api(`/report/${savedId}/replay.html`);
  $("delete-saved").hidden = !localStorage.getItem(DELETE_KEY + savedId);
}

$("copy-link").onclick = async () => {
  try {
    await navigator.clipboard.writeText($("saved-link").href);
    savedNews(t("Link copied."));
  } catch {
    savedNews(t("Couldn’t copy the link. Select it above and copy it yourself."));
  }
};

$("get-video").onclick = async () => {
  if ($("get-video").getAttribute("aria-disabled")) return;
  const id = savedId, address = api(`/report/${id}/video`);
  const failed = t("The video couldn’t be made. Please try again in a minute.");
  let message = failed;
  $("get-video").setAttribute("aria-disabled", "true");
  savedNews(t("Making the video. This can take a minute…"));
  try {
    let reply = await fetch(address, {method: "POST"});
    let {state, message: problem} = await reply.json();
    while (reply.ok && state === "making" && id === savedId) {
      await wait(1500);
      reply = await fetch(address);
      ({state} = await reply.json());
    }
    if (state === "ready") {
      const link = make("a");
      link.href = api(`/report/${id}/video.mp4`);
      link.click();
      message = t("The video is ready and is downloading.");
    } else if (problem) {
      message = problem;
    }
  } catch {}
  $("get-video").removeAttribute("aria-disabled");
  if (id === savedId) savedNews(message);
};

$("delete-saved").onclick = async () => {
  if (!confirm(t("Delete this saved test? Its link will stop working for everyone."))) return;
  const id = savedId;
  let gone = false, message;
  try {
    const reply = await fetch(api(`/report/${id}/delete`), {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({key: localStorage.getItem(DELETE_KEY + id)}),
    });
    ({message} = await reply.json());
    gone = reply.ok || reply.status === 404;
  } catch {
    message = t("Open Door is not answering. Check that app.py is still running.");
  }
  savedNews(message);
  if (!gone) return;
  localStorage.removeItem(DELETE_KEY + id);
  savedId = null;
  player.final = {...player.final, saved: null};  // playing it again must not bring the link back
  $("saved-until").hidden = $("saved-place").hidden = $("saved-actions").hidden = true;
  $("saved-news").focus();
};

// Used by the page of a saved test: the results are there at once, and can be played back.
function showSavedReport(test) {
  playAgain(test, true);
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
    ? t(askLeft === 1 ? "1 question left for this report." : "{n} questions left for this report.", {n: askLeft})
    : t("You’ve used all the questions for this report.");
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
    const reply = await fetch(api(`/ask?report=${encodeURIComponent(key)}`));
    const chat = await reply.json();
    if (askKey !== key || !reply.ok) return;
    for (const question of chat.quick) {
      const button = make("button", "secondary", question);
      button.type = "button";
      button.onclick = () => askQuestion(question, false);
      $("quick").append(button);
    }
    for (const {question, answer} of chat.history) {
      chatEntry("question", t("You asked:"), question);
      chatEntry("answer", t("Answer:"), answer);
    }
    askLeft = chat.left;
    showAskState();
    $("ask-open").hidden = $("ask-pinned").hidden = false;
  } catch {}  // without the chat, the results are still complete
}

async function askQuestion(text, typed) {
  if (askBusy) return;
  if (askLeft <= 0) return askAlert(t("You’ve used all the questions for this report."));
  const question = text.trim();
  if (!question) {
    askAlert(t("Type a question, or choose one of the quick questions."));
    return $("question").focus();
  }
  const key = askKey;
  askAlert("");
  askBusy = true;
  showAskState();
  const asked = chatEntry("question", t("You asked:"), question);
  const waiting = chatEntry("answer waiting", t("Answer:"), t("Thinking…"));
  showEntry(asked);
  $("ask-news").textContent = t("Asking the AI. The answer will be read out when it arrives.");
  let reply = null, data;
  try {
    reply = await fetch(api("/ask"), {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({report: key, question}),
    });
    data = await reply.json();
  } catch {
    data = {message: t("Open Door is not answering. Check that app.py is still running.")};
  }
  if (askKey !== key) return;
  askBusy = false;
  if ("left" in data) askLeft = data.left;
  if (reply?.ok) {
    waiting.className = "answer";
    waiting.replaceChildren(make("b", "", t("Answer:")), data.answer);
    showEntry(asked);
    if (typed) $("question").value = "";
    $("ask-news").textContent = t("Answer: {answer}", {answer: data.answer});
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
