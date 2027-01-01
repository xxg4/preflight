// Preflight's page: a link (or, in 2b, a .zip) in, the questions, the report out.
//
// Everything a check says comes from the server, which reads it from the agents' state: this file decides nothing
// about the law, and words no verdict. It inserts what the server sends as text only: it builds elements and sets their
// textContent, and never parses a string as markup, because a scanned repo's field names, routes and paths reach the
// page, and one written to look like markup must stay text. The page's content security policy refuses inline script
// and style besides.
"use strict";

const POLL_MS = 700;
const SCREENS = ["landing", "input", "processing", "questions", "error", "results"];
const STATUS_LABELS = { fix: "To fix", confirm: "To confirm", met: "Met" };
const SEVERITY_LABELS = { high: "High", medium: "Medium", low: "Low" };
const LINK_ERRORS = new Set(["bad_link", "not_found"]);        // fixed by changing the link, so shown beside it
const UPLOAD_ERRORS = new Set(["not_a_zip", "too_large", "unsafe_archive"]);   // fixed by changing the archive
const MAX_UPLOAD_BYTES = 200 * 1024 * 1024;                     // the server's limit, checked here before sending
const SESSION_KEY = "preflight-check";

const app = {
  health: null,
  screen: "landing",
  method: "link",
  target: "",            // the link (or folder) the check started from, kept for "try again"
  file: null,            // the .zip chosen, kept for "try again"
  jobId: null,
  generation: 0,         // bumped by every new flow, so a late answer from an old one is ignored
  pollTimer: null,
  lastStep: null,
  questions: [],
  questionIndex: 0,
  answers: {},           // {question id: {part id: {choice, text}}}
  report: null,
  filters: { status: "all", severity: "all" },
};

const $ = (id) => document.getElementById(id);

// ---------------------------------------------------------------------------------------------------------------
// Building the page: elements from text, never from markup
// ---------------------------------------------------------------------------------------------------------------

function el(tag, props, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? "" : String(value));
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

function icon(name) {
  return $(`icon-${name}`).content.firstElementChild.cloneNode(true);
}

function plural(count, one, many) {
  return `${count} ${count === 1 ? one : many}`;
}

// ---------------------------------------------------------------------------------------------------------------
// The server
// ---------------------------------------------------------------------------------------------------------------

const LOST = { kind: "lost", title: "Lost touch with Preflight's server",
               message: "The page couldn't reach the server on this machine. Check that run_web.py is still running, then try again." };

async function call(method, path, body, headers) {
  const options = { method, headers: { ...(headers || {}) } };
  if (body !== undefined) {
    if (body instanceof Blob) {
      options.body = body;
    } else {
      options.headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(body);
    }
  }
  let response;
  try {
    response = await fetch(path, options);
  } catch (error) {
    return { ok: false, status: 0, error: LOST };
  }
  let data = null;
  try { data = await response.json(); } catch (error) { data = null; }
  if (response.ok) return { ok: true, status: response.status, data };
  const error = (data && data.error) || { kind: "http", title: "Something went wrong",
                                          message: `The server answered ${response.status}. Try again.` };
  return { ok: false, status: response.status, error };
}

// ---------------------------------------------------------------------------------------------------------------
// Screens
// ---------------------------------------------------------------------------------------------------------------

function show(name) {
  for (const screen of SCREENS) $(`screen-${screen}`).hidden = screen !== name;
  app.screen = name;
  window.scrollTo(0, 0);
  const heading = $(`screen-${name}`).querySelector("h1");
  if (heading) heading.focus({ preventScroll: true });
}

function announce(text) {
  $("live").textContent = text;
}

function remember(jobId) {
  try {
    if (jobId) window.sessionStorage.setItem(SESSION_KEY, jobId);
    else window.sessionStorage.removeItem(SESSION_KEY);
  } catch (error) { /* storage refused: a reload starts over */ }
}

function stopPolling() {
  clearTimeout(app.pollTimer);
  app.pollTimer = null;
  app.generation += 1;
}

function goLanding() {
  stopPolling();
  remember(null);
  app.jobId = null;
  app.target = "";
  app.answers = {};
  $("repo-url").value = "";
  $("zip-input").value = "";
  chooseFile(null);
  setMethod("link");
  show("landing");
}

// ---------------------------------------------------------------------------------------------------------------
// Landing, and whether this server can run a check at all
// ---------------------------------------------------------------------------------------------------------------

async function loadHealth() {
  const result = await call("GET", "/api/health");
  if (!result.ok) return;
  app.health = result.data;
  const list = $("not-ready-list");
  list.replaceChildren(...(app.health.problems || []).map((problem) => el("li", { text: problem })));
  $("not-ready").hidden = app.health.ready;
  if (app.health.folders) {
    // run_web.py's developer switch is on: the one time the page speaks of folders.
    $("repo-url-label").textContent = "Public repository link, or a folder on this machine (developer switch on)";
    $("repo-url").placeholder = "https://github.com/your-org/your-app, or a folder path";
  }
}

// ---------------------------------------------------------------------------------------------------------------
// Where's your code?
// ---------------------------------------------------------------------------------------------------------------

function setMethod(method) {
  app.method = method;
  $("tab-link").setAttribute("aria-pressed", String(method === "link"));
  $("tab-zip").setAttribute("aria-pressed", String(method === "zip"));
  $("panel-link").hidden = method !== "link";
  $("panel-zip").hidden = method !== "zip";
  clearInputError();
}

function inputError(title, message) {
  $("input-error-title").textContent = title ? `${title}.` : "";
  $("input-error-message").textContent = message || "";
  $("input-error").hidden = false;
  announce(`${title || ""} ${message || ""}`.trim());
}

function clearInputError() {
  $("input-error").hidden = true;
}

async function submitInput() {
  if (app.method === "zip") return submitZip();
  const target = $("repo-url").value.trim();
  if (!target) {
    inputError("", "Enter a repository link to continue.");
    return;
  }
  await startScan(target);
}

async function startScan(target) {
  const button = $("continue");
  button.disabled = true;
  const result = await call("POST", "/api/scan", { url: target });
  button.disabled = false;
  if (!result.ok) {
    if (app.screen !== "input") show("input");
    inputError(result.error.title, result.error.message);
    return;
  }
  app.target = target;
  begin(result.data);
}

function begin(view) {
  stopPolling();
  app.jobId = view.id;
  app.answers = {};
  app.questions = [];
  app.lastStep = null;
  remember(view.id);
  renderProcessing(view);
  show("processing");
  poll();
}

function chooseFile(file) {
  app.file = file || null;
  $("zip-prompt").textContent = app.file ? app.file.name : "Drop a .zip here or click to choose";
  clearInputError();
}

async function submitZip() {
  const file = app.file;
  if (!file) {
    inputError("", "Choose a .zip file to continue.");
    return;
  }
  // The server checks both again; these spare sending a file it would refuse.
  if (!/\.zip$/i.test(file.name)) {
    inputError("That isn't a .zip file", "Preflight takes a .zip of your code. On GitHub: Code → Download ZIP.");
    return;
  }
  if (file.size > MAX_UPLOAD_BYTES) {
    inputError("That archive is too large", "A .zip can be up to 200 MB. Leave out what isn't code, such as build output, dependencies or data files, and try again.");
    return;
  }
  const button = $("continue");
  button.disabled = true;
  button.textContent = "Uploading…";
  const result = await call("POST", `/api/upload?name=${encodeURIComponent(file.name)}`, file,
                            { "Content-Type": "application/zip" });
  button.disabled = false;
  button.textContent = "Continue";
  if (!result.ok) {
    if (app.screen !== "input") show("input");
    setMethod("zip");
    inputError(result.error.title, result.error.message);
    return;
  }
  begin(result.data);
}

// ---------------------------------------------------------------------------------------------------------------
// Following a check: what the agents are doing, polled from the server
// ---------------------------------------------------------------------------------------------------------------

async function poll() {
  const generation = app.generation;
  const result = await call("GET", `/api/jobs/${encodeURIComponent(app.jobId)}`);
  if (generation !== app.generation) return;
  if (!result.ok) {
    if (result.status === 404) {
      remember(null);
      showError(result.error, null);
    } else if (result.status === 0) {
      showError(result.error, "poll");
    } else {
      app.pollTimer = setTimeout(poll, POLL_MS * 3);
    }
    return;
  }
  const job = result.data;
  if (job.status === "queued" || job.status === "running") {
    if (app.screen !== "processing") show("processing");
    renderProcessing(job);
    app.pollTimer = setTimeout(poll, POLL_MS);
  } else if (job.status === "awaiting_answers") {
    startQuestions(job);
  } else if (job.status === "done") {
    showResults(job);
  } else if (job.status === "failed") {
    showFailure(job);
  }
}

function renderProcessing(job) {
  // The Researcher is the third step: from there on the check is past the founder's answers.
  $("processing-title").textContent = job.step >= 2 ? "Checking your code against the law…" : "Reading your code…";
  $("processing-detail").textContent = job.detail || (job.steps[job.step] || {}).detail || "";
  const progress = job.progress && job.progress.line;
  $("processing-progress").hidden = !progress;
  $("processing-progress").textContent = progress || "";
  $("steps").replaceChildren(...job.steps.map((step, index) => {
    const state = index < job.step ? "done" : index === job.step ? "active" : "pending";
    const mark = state === "done" ? icon("done") : String(index + 1).padStart(2, "0");
    return el("li", { class: `step step-${state}`, "aria-current": state === "active" ? "step" : null },
              el("span", { class: "step-mark" }, mark), el("span", { class: "step-name", text: step.name }));
  }));
  if (app.lastStep !== job.step) {
    app.lastStep = job.step;
    announce(`Now running: ${job.steps[job.step].name}`);
  }
}

// ---------------------------------------------------------------------------------------------------------------
// The questions
// ---------------------------------------------------------------------------------------------------------------

function startQuestions(job) {
  stopPolling();
  app.questions = job.questions || [];
  app.questionIndex = 0;
  if (!app.questions.length) {
    submitAnswers();                       // nothing to ask: straight on to the law
    return;
  }
  show("questions");
  renderQuestion();
}

function renderQuestion() {
  const question = app.questions[app.questionIndex];
  const total = app.questions.length;
  $("question-count").textContent = `Question ${app.questionIndex + 1} of ${total}`;
  $("question-title").textContent = question.title;
  $("question-bar").style.width = `${Math.round((app.questionIndex / total) * 100)}%`;
  $("question-text").textContent = question.text;
  $("question-why").textContent = question.why;
  $("question-places").replaceChildren(...(question.same_places_as
    ? [el("span", { class: "places-same", text: question.places_line })]
    : question.places.map((place) => el("span", { class: "chip-loc", text: place }))));
  $("question-parts").replaceChildren(...question.parts.map((part) => renderPart(question, part)));
  $("question-next").textContent = app.questionIndex === total - 1 ? "Get my report" : "Next question";
  announce(`Question ${app.questionIndex + 1} of ${total}: ${question.text}`);
  $("question-text").focus({ preventScroll: true });
}

function given(questionId, partId) {
  return (app.answers[questionId] || {})[partId] || { choice: "", text: "" };
}

function setGiven(questionId, partId, answer) {
  app.answers[questionId] = { ...(app.answers[questionId] || {}), [partId]: answer };
}

function renderPart(question, part) {
  const answer = given(question.id, part.id);
  const fieldId = `part-${question.id}-${part.id}`;
  const legend = part.prompt ? el("legend", { text: part.prompt }) : el("legend", { class: "sr-only", text: question.title });
  if (part.type === "text") {
    const box = el("textarea", { id: fieldId, class: "input-box", rows: 3, placeholder: "Type your answer, or leave it blank to skip",
                                 "aria-label": part.prompt || question.title });
    box.value = answer.text;
    box.addEventListener("input", () => setGiven(question.id, part.id, { choice: "", text: box.value }));
    return el("fieldset", { class: "part" }, legend, box);
  }
  const chosen = part.options.find((option) => option.value === answer.choice);
  const options = el("div", { class: "options" }, part.options.map((option) => el("button", {
    type: "button", class: "btn option", "aria-pressed": String(answer.choice === option.value), text: option.label,
    onclick: () => {
      // The words that go with a choice stay only while that choice does: never sent without it.
      const now = given(question.id, part.id);
      setGiven(question.id, part.id, { choice: option.value, text: now.choice === option.value ? now.text : "" });
      rerenderPart(question, part, fieldId);
    },
  })));
  const fieldset = el("fieldset", { class: "part", id: `${fieldId}-set` }, legend, options);
  if (chosen && chosen.detail) {
    const detailId = `${fieldId}-detail`;
    const input = el("input", { id: detailId, class: "input-box", type: "text", placeholder: "Optional", autocomplete: "off" });
    input.value = answer.text;
    input.addEventListener("input", () => setGiven(question.id, part.id, { choice: answer.choice, text: input.value }));
    fieldset.append(el("div", { class: "detail" }, el("label", { for: detailId, text: chosen.detail }), input));
  }
  return fieldset;
}

function rerenderPart(question, part, fieldId) {
  const old = $(`${fieldId}-set`);
  const fresh = renderPart(question, part);
  old.replaceWith(fresh);
  const pressed = fresh.querySelector('.option[aria-pressed="true"]');
  const detail = fresh.querySelector(".detail input");
  (detail || pressed || fresh).focus();
}

function nextQuestion() {
  if (app.questionIndex >= app.questions.length - 1) {
    submitAnswers();
  } else {
    app.questionIndex += 1;
    renderQuestion();
    window.scrollTo(0, 0);
  }
}

function skipQuestion() {
  delete app.answers[app.questions[app.questionIndex].id];
  nextQuestion();
}

function previousQuestion() {
  if (app.questionIndex === 0) {
    stopPolling();
    remember(null);
    show("input");
    return;
  }
  app.questionIndex -= 1;
  renderQuestion();
}

function answersToSend() {
  // Only what the founder gave: a skipped part is left out, and the server records it as unanswered.
  const sent = {};
  for (const question of app.questions) {
    for (const part of question.parts) {
      const answer = given(question.id, part.id);
      const text = (answer.text || "").trim();
      if (part.type === "text") {
        if (text) (sent[question.id] = sent[question.id] || {})[part.id] = { text };
      } else if (answer.choice) {
        (sent[question.id] = sent[question.id] || {})[part.id] = { choice: answer.choice, text };
      }
    }
  }
  return sent;
}

async function submitAnswers() {
  const button = $("question-next");
  button.disabled = true;
  const result = await call("POST", `/api/jobs/${encodeURIComponent(app.jobId)}/answers`, { answers: answersToSend() });
  button.disabled = false;
  if (!result.ok) {
    showError(result.error, null);
    return;
  }
  app.lastStep = null;
  renderProcessing(result.data);
  show("processing");
  poll();
}

// ---------------------------------------------------------------------------------------------------------------
// When a check stops
// ---------------------------------------------------------------------------------------------------------------

function showFailure(job) {
  stopPolling();
  const error = job.error;
  if (LINK_ERRORS.has(error.kind) || UPLOAD_ERRORS.has(error.kind)) {
    remember(null);
    show("input");
    setMethod(UPLOAD_ERRORS.has(error.kind) ? "zip" : "link");
    inputError(error.title, error.message);
    return;
  }
  showError(error, error.retry);
}

function showError(error, retry) {
  $("error-title").textContent = error.title;
  $("error-message").textContent = error.message;
  $("error-retry").hidden = !retry;
  $("error-retry").onclick = () => tryAgain(retry);
  show("error");
  announce(`${error.title}. ${error.message}`);
}

async function tryAgain(retry) {
  if (retry === "resume") {
    const result = await call("POST", `/api/jobs/${encodeURIComponent(app.jobId)}/retry`);
    if (!result.ok) {
      showError(result.error, null);
      return;
    }
    app.lastStep = null;
    renderProcessing(result.data);
    show("processing");
    poll();
  } else if (retry === "rescan") {
    // A new check from the same code. After a reload the page no longer holds the file or the link, so it asks again.
    if (app.method === "zip" && app.file) await submitZip();
    else if (app.method === "link" && app.target) await startScan(app.target);
    else show("input");
  } else if (retry === "poll") {
    show("processing");
    poll();
  }
}

// ---------------------------------------------------------------------------------------------------------------
// The report
// ---------------------------------------------------------------------------------------------------------------

function showResults(job) {
  stopPolling();
  app.report = job.report;
  renderResults(job);
  show("results");
  announce(`Report ready: ${job.report.verdict}.`);
}

function repoLine(job) {
  const repo = job.repo;
  const parts = [repo.name];
  if (repo.commit) parts.push(`commit ${repo.commit.slice(0, 10)}`);
  else if (repo.upload) parts.push(`uploaded ${repo.upload.file_name}`, `sha256 ${repo.upload.sha256.slice(0, 12)}`);
  else if (repo.source === "folder") parts.push("a folder on this machine");
  return parts.join(" · ");
}

function headline(report, name) {
  const { fix, confirm } = report.counts;
  if (fix) return `${plural(fix, "thing", "things")} to fix before ${name} can launch`;
  if (confirm) return `${plural(confirm, "thing", "things")} to confirm before launch`;
  return "Nothing to fix or confirm before launch";
}

function renderResults(job) {
  const report = job.report;
  $("results-repo").textContent = repoLine(job);
  $("results-title").textContent = headline(report, job.repo.name);
  $("download-state").href = `/api/jobs/${encodeURIComponent(job.id)}/state`;

  const verdict = $("verdict");
  verdict.className = `card verdict tone-${report.tone}`;
  $("verdict-icon").replaceChildren(icon(report.tone));
  $("verdict-label").textContent = report.verdict;
  $("verdict-reason").textContent = report.verdict_reason;
  $("count-fix").textContent = report.counts.fix;
  $("count-confirm").textContent = report.counts.confirm;
  $("count-met").textContent = report.counts.met;

  $("items").replaceChildren(...report.items.map((item, index) => renderItem(item, index)));
  setFilter("status", "all");                 // a new report opens unfiltered, its buttons saying so
  setFilter("severity", "all");

  const notJudged = report.not_judged;
  $("not-judged").hidden = !notJudged;
  if (notJudged) {
    $("not-judged-sentence").textContent = notJudged.sentence;
    $("not-judged-list").replaceChildren(...notJudged.points.map((point) => el("li", { text: point })));
  }

  $("answers-list").replaceChildren(...report.answers.map((row) => el("div", { class: "answer-row" },
    el("div", { class: "answer-label", text: `Question ${row.question} · ${row.title}${row.prompt ? ` — ${row.prompt}` : ""}` }),
    el("div", { class: "answer-value", text: row.answer }))));
  $("answers-list").hidden = true;
  $("answers-toggle").setAttribute("aria-expanded", "false");
  $("disclaimer").textContent = report.disclaimer;
}

function renderItem(item, index) {
  const bodyId = `item-${index}-body`;
  const title = el("span", { class: "row-title" },
                   item.number ? el("span", { class: "row-number", text: `${item.number}.` }) : null, item.title);
  const meta = el("span", { class: "row-meta" },
                  item.severity && SEVERITY_LABELS[item.severity]
                    ? el("span", { class: `chip sev-${item.severity}`, text: SEVERITY_LABELS[item.severity] }) : null,
                  item.law.length ? el("span", { class: "row-ref", text: item.law[0].citation }) : null,
                  icon("chevron"));
  const head = el("button", { type: "button", class: "btn row-head", "aria-expanded": "false", "aria-controls": bodyId },
                  el("span", { class: `chip badge-${item.status}`, text: STATUS_LABELS[item.status] }), title, meta);
  const body = el("div", { class: "row-body", id: bodyId, hidden: true }, renderBody(item, index));
  head.addEventListener("click", () => {
    const open = head.getAttribute("aria-expanded") !== "true";
    head.setAttribute("aria-expanded", String(open));
    body.hidden = !open;
  });
  return el("div", { class: "card row", "data-status": item.status, "data-severity": item.severity || "" }, head, body);
}

function renderBody(item, index) {
  const parts = item.explanation.map((sentence) => el("p", { class: "explanation", text: sentence }));
  if (item.where.length || item.where_note) {
    parts.push(el("div", { class: "where" }, el("span", { class: "where-label", text: "Where" }),
      item.where.length ? item.where.map((place) => el("span", { class: "chip-loc", text: place }))
                        : el("span", { class: "where-note", text: item.where_note })));
  }
  if (item.confirm.length) {
    parts.push(el("ul", { class: "confirm-list" },
      item.confirm.map((line) => el("li", {}, el("span", { class: "box", "aria-hidden": "true" }), el("span", { text: line })))));
  }
  if (item.law.length) {
    parts.push(renderLaw(item.law[0]));
    if (item.law.length > 1) {
      const moreId = `item-${index}-more`;
      const more = el("div", { class: "more-law", id: moreId, hidden: true }, item.law.slice(1).map(renderLaw));
      const count = item.law.length - 1;
      const toggle = el("button", { type: "button", class: "btn link more-toggle", "aria-expanded": "false",
                                    "aria-controls": moreId, text: `More articles (${count})` });
      toggle.addEventListener("click", () => {
        const open = toggle.getAttribute("aria-expanded") !== "true";
        toggle.setAttribute("aria-expanded", String(open));
        more.hidden = !open;
        toggle.textContent = open ? `Fewer articles` : `More articles (${count})`;
      });
      parts.push(toggle, more);
    }
  } else if (item.law_note) {                 // an item the scan made: no article applies, and the box says so
    parts.push(el("div", { class: "law" }, el("p", { class: "law-none", text: item.law_note })));
  }
  return parts;
}

function renderLaw(law) {
  return el("div", { class: "law" },
    el("div", { class: "law-head", text: `THE LAW · ${law.citation}` }),
    law.lead_in ? el("div", { class: "law-lead", text: law.lead_in }) : null,
    el("blockquote", { class: "law-text", text: `“${law.text}”` }),
    law.why ? el("div", { class: "law-why", text: `Why it applies here: ${law.why}` }) : null);
}

function setFilter(kind, value) {
  app.filters[kind] = value;
  for (const button of document.querySelectorAll(`.filter[data-${kind}]`)) {
    button.setAttribute("aria-pressed", String(button.dataset[kind] === value));
  }
  applyFilters();
}

function applyFilters() {
  let shown = 0;
  for (const row of $("items").children) {
    const visible = (app.filters.status === "all" || row.dataset.status === app.filters.status)
      && (app.filters.severity === "all" || row.dataset.severity === app.filters.severity);
    row.hidden = !visible;
    shown += visible ? 1 : 0;
  }
  $("no-items").hidden = shown > 0;
}

// ---------------------------------------------------------------------------------------------------------------
// The theme
// ---------------------------------------------------------------------------------------------------------------

function currentTheme() {
  const chosen = document.documentElement.getAttribute("data-theme");
  if (chosen) return chosen;
  return window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

function labelThemeButton() {
  $("theme").setAttribute("aria-label", currentTheme() === "dark" ? "Switch to light mode" : "Switch to dark mode");
}

function toggleTheme() {
  const next = currentTheme() === "dark" ? "light" : "dark";
  document.documentElement.setAttribute("data-theme", next);
  try { window.localStorage.setItem("preflight-theme", next); } catch (error) { /* kept for this visit only */ }
  labelThemeButton();
}

// ---------------------------------------------------------------------------------------------------------------
// Start
// ---------------------------------------------------------------------------------------------------------------

function wire() {
  $("home").addEventListener("click", goLanding);
  $("theme").addEventListener("click", toggleTheme);
  $("start").addEventListener("click", () => { show("input"); $("repo-url").focus(); });
  $("input-back").addEventListener("click", goLanding);
  $("tab-link").addEventListener("click", () => setMethod("link"));
  $("tab-zip").addEventListener("click", () => setMethod("zip"));
  $("continue").addEventListener("click", submitInput);
  $("repo-url").addEventListener("keydown", (event) => { if (event.key === "Enter") submitInput(); });
  $("repo-url").addEventListener("input", clearInputError);
  $("zip-input").addEventListener("change", () => chooseFile($("zip-input").files[0]));
  const dropzone = $("dropzone");
  dropzone.addEventListener("dragover", (event) => { event.preventDefault(); dropzone.classList.add("dragging"); });
  dropzone.addEventListener("dragleave", () => dropzone.classList.remove("dragging"));
  dropzone.addEventListener("drop", (event) => {
    event.preventDefault();
    dropzone.classList.remove("dragging");
    chooseFile(event.dataTransfer.files[0]);
  });
  $("question-next").addEventListener("click", nextQuestion);
  $("question-skip").addEventListener("click", skipQuestion);
  $("question-back").addEventListener("click", previousQuestion);
  $("error-back").addEventListener("click", goLanding);
  $("export").addEventListener("click", () => window.print());
  // A report with a point not judged: the Judge and the Advisor run again from the saved answers.
  $("not-judged-retry").addEventListener("click", () => tryAgain("resume"));
  $("answers-toggle").addEventListener("click", () => {
    const open = $("answers-toggle").getAttribute("aria-expanded") !== "true";
    $("answers-toggle").setAttribute("aria-expanded", String(open));
    $("answers-list").hidden = !open;
  });
  for (const button of document.querySelectorAll(".filter[data-status]")) {
    button.addEventListener("click", () => setFilter("status", button.dataset.status));
  }
  for (const button of document.querySelectorAll(".filter[data-severity]")) {
    button.addEventListener("click", () => setFilter("severity", button.dataset.severity));
  }
  labelThemeButton();
}

function resume() {
  // A reload goes back to the check this tab started, wherever it is now. Answers typed but not sent are not kept.
  let jobId = null;
  try { jobId = window.sessionStorage.getItem(SESSION_KEY); } catch (error) { jobId = null; }
  if (!jobId) return false;
  app.jobId = jobId;
  show("processing");
  poll();
  return true;
}

wire();
loadHealth();
if (!resume()) show("landing");
