// The page. It knows nothing about SQL safety: it only calls the public API.
import { chooseLanguage, currentLanguage, t } from "./text.js";
import { clauses, tokenize } from "./sql.js";

const $ = (id) => document.getElementById(id);
const region = () => (currentLanguage() === "fa" ? "fa-IR" : "en-US");
const digits = { format: (n) => new Intl.NumberFormat(region(), { maximumFractionDigits: 2 }).format(n) };
const plainDigits = { format: (n) => new Intl.NumberFormat(region(), { useGrouping: false }).format(n) };

/** Builds an element. Text always goes in as text, never as markup. */
function h(tag, props = {}, ...children) {
  const element = Object.assign(document.createElement(tag), props);
  element.append(...children.flat().filter((child) => child != null));
  return element;
}

/** Persian text with its Latin names set apart, so that both directions read correctly. */
function mixed(text) {
  const word = /[A-Za-z_](?:[\w.:\/-]*\w)?/.source;
  const names =
    currentLanguage() === "en"
      ? /([a-z]\w*[_.]\w[\w.]*)/i // in English only names such as orders.status stand apart
      : new RegExp(`(${word}(?:\\([^)]*\\))?(?: ${word})*)`);
  return text.split(names).map((part, i) => (i % 2 ? h("bdi", {}, part) : part));
}

// --- calls

async function call(method, path, body) {
  let reply;
  try {
    reply = await fetch(`v1/${path}`, {
      method,
      headers: { "Accept-Language": currentLanguage(), ...(body && { "Content-Type": "application/json" }) },
      body: body && JSON.stringify(body),
    });
  } catch {
    throw new Error(t("offline"));
  }
  const answer = await reply.json();
  if (!reply.ok) throw failure(answer);
  return answer;
}

function failure({ error }) {
  const detail = error.code === "query_failed" ? ` ${error.details?.[0] ?? ""}` : "";
  return new Error(error.message + detail);
}

/** Asks a question and reports each stage as the server starts it. */
async function askInStages(body, signal, onStage) {
  const reply = await fetch("v1/questions/stream", {
    method: "POST",
    headers: { "Accept-Language": currentLanguage(), "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  });
  if (!reply.ok) throw failure(await reply.json());
  const reader = reply.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) throw new Error(t("cutOff"));
    buffer += value;
    const lines = buffer.split("\n");
    buffer = lines.pop();
    for (const event of lines.map((line) => JSON.parse(line))) {
      if (event.stage === "done") return event.response;
      if (event.stage === "error") throw failure(event);
      onStage(event.stage);
    }
  }
}

// --- the machine's side: what it can read, what it is doing, what it will read

let schema = null;

function showSchema() {
  if (!schema) return $("side").replaceChildren();
  const tables = schema.tables.map((table) =>
    h("div", {}, h("dt", {}, table.name), h("dd", {}, table.columns.map((c) => c.name).join(", "))),
  );
  const list = h("dl", { className: "tables", dir: "ltr" }, tables);
  const open = matchMedia("(min-width: 52rem)").matches;
  $("side").replaceChildren(h("details", { open }, h("summary", {}, t("tables")), list));
}

function stageLog() {
  const list = h("ol", { className: "stages" });
  const note = h("p", { className: "note" }, t("patience"));
  $("side").replaceChildren(list, note);
  let current = null;
  let started = 0;
  const seconds = () => t("seconds", digits.format(Math.round((performance.now() - started) / 1000)));
  const timer = setInterval(() => current && (current.lastChild.textContent = seconds()), 1000);
  const finish = () => {
    if (!current) return;
    current.classList.remove("now");
    current.lastChild.textContent = performance.now() - started >= 1000 ? seconds() : "";
  };
  return {
    next(stage) {
      finish();
      started = performance.now();
      const time = h("span", { className: "time", ariaHidden: "true" });
      current = h("li", { className: "now" }, h("span", {}, t(stage)), time);
      list.append(current);
    },
    end() {
      finish();
      clearInterval(timer);
      note.remove();
    },
  };
}

function showReads(proposal) {
  const tables = Object.entries(proposal.tables).map(([name, columns]) =>
    h("div", {}, h("dt", {}, name), h("dd", {}, columns.join(", ") || "—")),
  );
  const { rows, seconds } = proposal.limits;
  $("side").replaceChildren(
    h("h2", {}, t("reads")),
    h("dl", { className: "tables", dir: "ltr" }, tables),
    h("p", { className: "note" }, t("limits", digits.format(rows), digits.format(seconds))),
  );
}

// --- the spread: every clause of the SQL faces its meaning

function code(tokens, params) {
  return tokens.map(({ kind, text }) => {
    if (kind !== "value") return h("span", { className: kind }, text);
    const value = params.shift();
    const shown = value === null ? "NULL" : String(value);
    const chip = h("bdi", { className: "chip", title: t("bound") }, shown);
    return h("span", { className: "value" }, text, chip);
  });
}

function showSpread(proposal) {
  const parts = clauses(proposal.sql);
  const params = [...proposal.params];
  const paired =
    parts.length === proposal.operations.length &&
    parts.every((part, i) => part.name === proposal.operations[i].name);
  const rows = paired
    ? parts.map((part, i) => [[proposal.operations[i]], part.tokens])
    : [[proposal.operations, tokenize(proposal.sql)]];
  $("spread").replaceChildren(
    ...rows.map(([operations, tokens]) =>
      h("div", { className: "split pair" },
        h("div", { className: "human" }, operations.map((o) => h("p", {}, mixed(o.meaning)))),
        h("pre", { className: "machine", dir: "ltr" }, h("code", {}, code(tokens, params))),
      ),
    ),
  );
}

// --- decisions

let proposal = null;
let question = { question: "", clarification: "" };

function button(text, onclick, className = "") {
  return h("button", { type: "button", className, onclick }, text);
}

function clear() {
  proposal = null;
  $("spread").replaceChildren();
  $("actions").hidden = true;
  $("result").hidden = true;
}

function notice(text, kind) {
  $("actions").hidden = false;
  $("tools").replaceChildren();
  const lines = text.split("\n").map((line) => h("p", {}, mixed(line)));
  $("decide").replaceChildren(h("div", { className: `notice ${kind}`, role: "alert" }, lines));
}

function show(answer) {
  if (answer.kind === "clarify") return showClarify(answer.message);
  if (answer.kind !== "ready") {
    showSchema();
    return notice(answer.message, answer.kind === "refused" ? "refused" : "warning");
  }
  proposal = answer;
  showReads(answer);
  showSpread(answer);
  showDecision();
  if (answer.result) showResult(answer.result);
}

function showDecision() {
  const warnings = proposal.warnings.map((w) => h("p", { className: "notice warning", role: "alert" }, mixed(w)));
  if (warnings.length) warnings.push(h("p", {}, t("ifRight")));
  const run = button(t(proposal.result ? "runAgain" : "run"), runProposal, "go");
  $("decide").replaceChildren(
    ...warnings,
    h("div", { className: "row" }, run, button(t("edit"), showEditor, "plain"), button(t("cancel"), cancel, "plain")),
  );
  const copy = button(t("copy"), async () => {
    copy.textContent = (await copyText(proposal.sql)) ? t("copied") : t("notCopied");
    setTimeout(() => (copy.textContent = t("copy")), 1500);
  }, "quiet");
  $("tools").replaceChildren(copy);
  $("actions").hidden = false;
  return run;
}

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    // Some browsers close the clipboard to pages; the older way still works after a click.
    const holder = h("textarea", { value: text, readOnly: true, className: "offscreen" });
    document.body.append(holder);
    holder.select();
    const copied = document.execCommand("copy");
    holder.remove();
    return copied;
  }
}

function cancel() {
  clear();
  showSchema();
  $("question").focus();
}

function showClarify(message) {
  showSchema();
  notice(message, "question");
  const input = h("input", { type: "text", maxLength: 1000, ariaLabel: t("yourAnswer"), required: true });
  const form = h("form", { className: "row answer" }, input, h("button", {}, t("continue")));
  form.onsubmit = (event) => {
    event.preventDefault();
    if (input.value.trim()) ask(question.question, input.value.trim());
  };
  $("decide").append(form);
  input.focus();
}

async function runProposal(event) {
  const run = event?.currentTarget;
  if (run) [run.disabled, run.textContent] = [true, t("running")];
  const { sql, params } = proposal;
  try {
    const result = await call("POST", "queries/run", { sql, params });
    proposal = { ...proposal, result };
    showDecision();
    showResult(result);
  } catch (error) {
    showDecision();
    $("decide").prepend(h("p", { className: "notice refused", role: "alert" }, mixed(error.message)));
  }
}

function asNumber(text) {
  const latin = text.trim().replace(/[۰-۹]/g, (d) => "۰۱۲۳۴۵۶۷۸۹".indexOf(d)).replace(/[,٬]/g, "");
  return /^-?\d+(\.\d+)?$/.test(latin) ? Number(latin) : NaN;
}

function valueToSend({ text, kind }) {
  return kind === "null" ? null : kind === "number" ? asNumber(text) : text;
}

/** One value with its kind. A new value is taken as a number while it looks like one. */
function valueField(value, i) {
  const label = t("value", digits.format(i + 1));
  const kinds = { text: t("text"), number: t("number"), null: t("empty") };
  const kind = h("select", { ariaLabel: t("kindOf", label) },
    Object.entries(kinds).map(([name, title]) => h("option", { value: name }, title)));
  const input = h("input", { type: "text", dir: "auto", value: value.text, ariaLabel: label });
  const sync = () => {
    kind.value = value.kind || "text";
    input.disabled = value.kind === "null";
  };
  input.oninput = () => {
    value.text = input.value;
    if (value.guess) value.kind = /^[-۰-۹0-9]/.test(value.text) && !/^0\d/.test(value.text) && !Number.isNaN(asNumber(value.text)) ? "number" : "text";
    sync();
  };
  kind.onchange = () => {
    value.guess = false;
    value.kind = kind.value;
    sync();
  };
  value.kind ||= "text";
  sync();
  return h("div", { className: "field" }, h("span", {}, label), h("div", { className: "row" }, input, kind));
}

function showEditor() {
  const before = proposal;
  const text = h("textarea", { className: "editor", dir: "ltr", spellcheck: false, value: before.sql });
  text.setAttribute("aria-label", t("sqlText"));
  text.rows = Math.min(14, Math.ceil(before.sql.length / 42) + 2);
  // SQLite compares numbers and text differently, so the kind of each value is explicit.
  let values = before.params.map((value) => ({
    text: value === null ? "" : String(value),
    kind: value === null ? "null" : typeof value === "number" ? "number" : "text",
  }));
  const fields = h("div", { className: "values" });
  const drawFields = () => {
    const count = tokenize(text.value).filter((token) => token.kind === "value").length;
    if (count === fields.childElementCount) return;
    values = Array.from({ length: count }, (_, i) => values[i] ?? { text: "", kind: "", guess: true });
    fields.replaceChildren(...values.map(valueField));
  };
  text.oninput = drawFields;
  drawFields();
  $("spread").replaceChildren(
    h("div", { className: "split" },
      h("div", { className: "human" },
        h("p", {}, t("editHelp")), fields),
      h("div", { className: "machine" }, text)),
  );
  $("tools").replaceChildren();
  const check = button(t("check"), async () => {
    const params = values.map(valueToSend);
    const wrong = params.findIndex((value) => Number.isNaN(value));
    if (wrong >= 0) return problem(t("notNumber", digits.format(wrong + 1)));
    try {
      const answer = await call("POST", "queries/validate", { sql: text.value, params });
      if (answer.kind === "ready") return show(answer);
      problem(answer.message);
    } catch (error) {
      problem(error.message);
    }
  }, "go");
  const back = button(t("back"), () => show({ ...before, result: null }), "plain");
  const row = h("div", { className: "row" }, check, back);
  const problem = (message) =>
    $("decide").replaceChildren(h("p", { className: "notice refused", role: "alert" }, mixed(message)), row);
  $("decide").replaceChildren(row);
  $("result").hidden = true;
  text.focus();
}

// --- the result

function cell(value, column) {
  if (value === null) return h("td", { className: "empty" }, t("empty"));
  if (typeof value !== "number") return h("td", { dir: "auto" }, String(value));
  const format = /(^|_)id$/i.test(column) ? plainDigits : digits;
  return h("td", { className: "number" }, format.format(value));
}

function showResult(result) {
  const { columns, rows } = result;
  let title = t("rows", digits.format(result.row_count));
  if (result.truncated) title += t("more");
  const parts = [h("h2", {}, rows.length ? title : t("none"))];
  if (rows.length === 1 && columns.length === 1) {
    const only = cell(rows[0][0], columns[0]);
    parts[0] = h("h2", {}, `${t("answer")} `, h("bdi", {}, columns[0]));
    parts.push(h("p", { className: "single" }, only.textContent));
  } else if (rows.length) {
    const head = h("tr", {}, columns.map((c) => h("th", { scope: "col" }, h("bdi", {}, c))));
    const body = rows.map((row) => h("tr", {}, row.map((value, i) => cell(value, columns[i]))));
    const scroller = h("div", { className: "scroll", tabIndex: 0 }, h("table", {}, h("thead", {}, head), h("tbody", {}, body)));
    scroller.setAttribute("role", "region");
    scroller.setAttribute("aria-label", t("resultTable"));
    parts.push(scroller);
  }
  if (result.shortened) parts.push(h("p", { className: "note" }, t("shortened")));
  $("result").replaceChildren(...parts);
  $("result").hidden = false;
  $("result").focus({ preventScroll: true });
  $("result").scrollIntoView({ block: "nearest" });
}

// --- asking

let working = null;

async function ask(text, clarification = "") {
  working?.abort();
  const mine = (working = new AbortController());
  question = { question: text, clarification };
  clear();
  $("examples").hidden = true;
  $("submit").hidden = true;
  $("stop").hidden = false;
  const log = stageLog();
  try {
    const answer = await askInStages(question, mine.signal, log.next);
    log.end();
    if (working === mine) show(answer);
  } catch (error) {
    log.end();
    if (working !== mine) return;
    showSchema();
    if (error.name === "AbortError") notice(t("stopped"), "warning");
    else notice(error instanceof TypeError ? t("offline") : error.message, "refused");
  } finally {
    if (working === mine) {
      working = null;
      $("submit").hidden = false;
      $("stop").hidden = true;
    }
  }
}

$("ask").onsubmit = (event) => {
  event.preventDefault();
  const text = $("question").value.trim();
  if (text) ask(text);
  else $("question").focus();
};
$("stop").onclick = () => working?.abort();
$("question").onkeydown = (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    $("ask").requestSubmit();
  }
};

/** One example per kind of question, made from the tables that are really there. */
function showExamples() {
  const names = new Set(schema.tables.map((t) => t.name));
  let examples = [];
  if (["customers", "orders", "products"].every((name) => names.has(name))) {
    const cities = schema.tables.find((x) => x.name === "customers").columns.find((c) => c.name === "city").values;
    examples = ["example1", "example2", "example3"].map((key) => t(key, cities.at(-1)));
  } else {
    for (const table of schema.tables) {
      const column = table.columns.find((c) => c.values.length > 1);
      if (column) examples.push(t("anyExample", table.name, column.name));
    }
  }
  $("examples").replaceChildren(
    ...(examples.length ? [h("p", {}, t("forExample"))] : []),
    ...examples.slice(0, 3).map((text) =>
      button(text, () => { $("question").value = text; ask(text); }, "example")),
  );
}

// --- settings

function applySettings(settings) {
  $("database").textContent = settings.database;
  $("preview").checked = settings.preview;
  $("preview-state").textContent = t(settings.preview ? "previewOn" : "previewOff");
  $("open-settings").setAttribute("aria-label", `${$("preview-state").textContent}: ${t("openSettings")}`);
  $("statements").replaceChildren(
    ...settings.statements.map((s) => h("li", { className: s.enabled ? "on" : "" }, s.kind)),
  );
}

async function change(body) {
  $("settings-error").textContent = "";
  try {
    applySettings(await call("PATCH", "settings", body));
  } catch (error) {
    $("settings-error").textContent = error.message;
    applySettings(await call("GET", "settings"));
  }
  if (body.model) await refresh();
}

$("preview").onchange = (event) => change({ preview: event.target.checked });
$("model").onchange = (event) => change({ model: event.target.value });
$("open-settings").onclick = () => { $("settings").showModal(); refresh(); };

/** Reads settings and health again, and says plainly what is missing. */
async function refresh() {
  try {
    const [settings, health] = await Promise.all([call("GET", "settings"), call("GET", "health")]);
    applySettings(settings);
    const models = new Set([settings.model, ...health.models]);
    $("model").replaceChildren(...[...models].map((m) => h("option", { value: m, selected: m === settings.model }, m)));
    $("checks").replaceChildren(...health.checks.map((c) => h("li", { className: c.ok ? "ok" : "bad" }, mixed(c.message))));
    const bad = health.checks.filter((c) => !c.ok);
    $("problems").replaceChildren(...bad.map((c) => h("p", { className: "notice refused" }, mixed(c.message))));
    if (!schema && health.checks.find((c) => c.name === "database").ok) {
      schema = await call("GET", "schema");
      showSchema();
      showExamples();
    }
  } catch (error) {
    $("problems").replaceChildren(h("p", { className: "notice refused" }, error.message));
  }
}

/** Words of the page itself. What the server already said stays as it was said. */
function translatePage() {
  document.documentElement.lang = currentLanguage();
  document.documentElement.dir = currentLanguage() === "fa" ? "rtl" : "ltr";
  for (const element of document.querySelectorAll("[data-t]")) element.textContent = t(element.dataset.t);
  for (const element of document.querySelectorAll("[data-label]")) element.setAttribute("aria-label", t(element.dataset.label));
}

$("language").onclick = () => {
  working?.abort();
  chooseLanguage(currentLanguage() === "fa" ? "en" : "fa");
  translatePage();
  clear();
  $("examples").hidden = false;
  if (schema) {
    showSchema();
    showExamples();
  }
  refresh();
};

translatePage();
refresh();
