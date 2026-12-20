// GTM System console. Plain DOM building (textContent everywhere: page text never becomes HTML).
"use strict";

const LANE_NAMES = { buyers: "Buyers", investors: "Investors", partners: "Partners" };
const CHANNEL = { email: "Email", linkedin_invite: "LinkedIn invite", linkedin_dm: "LinkedIn message" };
const KIND = { interested: "Interested", question: "Question", referral: "Referral", not_now: "Not now",
  not_interested: "Not interested", out_of_office: "Out of office" };
const STAGES = [["discover", "Find"], ["read", "Read"], ["people", "People"], ["check", "Check"],
  ["rank", "Rank"], ["draft", "Draft"], ["sequence", "Follow-ups"]];
const ROLE_NAMES = { economic: "Decision-maker", technical: "Technical lead", finance: "Finance" };
const SIGNAL_NAMES = { funding: "Funding round" };  // others are named from their profile key
// profile keys to words; short acronyms (ai, hr, crm, saas...) in capitals
const ACRONYMS = /\b(ai|ml|api|crm|erp|hr|it|saas|b2b|ipo|[a-z]pu|vp|ceo|cto|cfo|coo)\b/gi;
const nice = (s) => s.replace(/_/g, " ").replace(ACRONYMS, (m) => (m.toLowerCase() === "saas" ? "SaaS" : m.toUpperCase()))
  .replace(/^./, (c) => c.toUpperCase());
const state = { searches: [], starting: [], person: {} };

function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) {
    if (kid === null || kid === undefined || kid === false) continue;
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return el;
}

async function api(path, opts = {}) {
  const res = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts,
    body: opts.body ? JSON.stringify(opts.body) : undefined });
  const data = res.headers.get("content-type")?.includes("json") ? await res.json() : null;
  if (res.status === 401 && path !== "/api/login") { showSignin(); throw new Error("Sign in first."); }
  if (!res.ok) throw new Error(data?.error || `Request failed (${res.status})`);
  return data;
}

function toast(msg) {
  const t = document.getElementById("toast");
  t.textContent = msg;
  t.classList.add("show");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => t.classList.remove("show"), 2600);
}

function link(url, text) {
  return h("a", { href: url, target: "_blank", rel: "noopener noreferrer" }, text || url);
}

const view = () => document.getElementById("view");
const searchOf = (runId) => state.searches.find((s) => s.run_id === runId);

// ---------- sign-in ----------
function showSignin() {
  document.getElementById("shell").hidden = true;
  document.getElementById("signin").hidden = false;
  document.getElementById("password").focus();
}

document.getElementById("signin-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const pw = document.getElementById("password");
  const err = document.getElementById("signin-error");
  try {
    await api("/api/login", { method: "POST", body: { password: pw.value } });
    pw.value = ""; err.textContent = "";
    start();
  } catch (e) { err.textContent = e.message; pw.select(); }
});

document.getElementById("signout").addEventListener("click", async () => {
  await api("/api/logout", { method: "POST" });
  location.hash = "";
  showSignin();
});

// ---------- rail ----------
async function loadSearches() {
  const data = await api("/api/searches");
  state.searches = data.searches;
  state.starting = data.starting;
  const box = document.getElementById("search-links");
  box.replaceChildren(
    ...state.starting.map((s) => h("a", { href: `#/starting/${s.job}`, "data-nav": `job-${s.job}`, class: "s-link" },
      h("span", { class: "s-name" }, s.name), h("span", { class: "s-meta" }, "starting"))),
    ...state.searches.slice(0, 12).map((s) => h("a", { href: `#/search/${s.run_id}`, "data-nav": `search-${s.run_id}`, class: "s-link" },
      h("span", { class: "s-name" }, s.name),
      h("span", { class: `s-meta ${s.state}` }, s.state === "running" ? "running" : `${LANE_NAMES[s.lane]}, ${s.ranked}`))));
  if (!state.searches.length && !state.starting.length) box.append(h("p", { class: "note" }, "No searches yet."));
}

async function loadReplyCount() {
  let n = 0;
  for (const s of latestPerLane()) n += (await api(`/api/runs/${s.run_id}/replies`)).length;
  document.getElementById("reply-count").textContent = n || "";
}

function latestPerLane() {
  const seen = new Set();
  return state.searches.filter((s) => !seen.has(s.lane) && seen.add(s.lane));
}

function markNav(key) {
  document.querySelectorAll(".rail a").forEach((a) => a.classList.toggle("on", a.dataset.nav === key));
}

// ---------- new search ----------
async function showNewSearch(lane = "buyers") {
  markNav("new");
  const o = await api(`/api/search-options?lane=${lane}`);
  const checks = (name, values, label, labels = {}, other = null) => h("fieldset", { class: "f-field" },
    h("legend", {}, label),
    h("div", { class: "chips" }, values.map((v) => h("label", { class: "chip" },
      h("input", { type: "checkbox", name, value: v, checked: true }), labels[v] || nice(v)))),
    other ? [h("label", { class: "other-label", for: `f-${other.name}` }, other.label),
      h("input", { class: "field", id: `f-${other.name}`, name: other.name, placeholder: other.placeholder }),
      h("small", {}, other.help)] : null);
  const radios = (name, values, pick, label, labels = {}) => h("fieldset", { class: "f-field" },
    h("legend", {}, label),
    h("div", { class: "chips" }, values.map((v) => h("label", { class: "chip" },
      h("input", { type: "radio", name, value: v, checked: String(v) === String(pick) }), labels[v] || String(v)))));
  const cost = h("div", { class: "cost" }, "");
  const err = h("p", { class: "warn-text", role: "alert" });
  const summary = h("dl", {});
  const form = h("form", { class: "search-form", novalidate: true }, h("div", { class: "f-fields" },
    radios("lane", Object.keys(LANE_NAMES), lane, "Looking for", LANE_NAMES),
    h("div", { class: "f-field" }, h("label", { for: "f-name" }, "Search name"),
      h("input", { class: "field", id: "f-name", name: "name", placeholder: `${LANE_NAMES[lane]}, ${o.region}, today` })),
    radios("region", o.regions, o.region, "Where"),
    checks("account_types", o.account_types, "Account types", {}, { name: "other_account_types",
      label: "Other account types (optional)", placeholder: "for example: robotics company, AI video startup, AI chip startup",
      help: "Separate with commas, up to 5. Untick everything above to search only these." }),
    checks("signals", o.signals, "Signals that show they need you now", SIGNAL_NAMES, { name: "other_signals",
      label: "Other signals (optional)", placeholder: "for example: launched an AI agent product, hired a Chief AI Officer",
      help: "Write each as something that happened, separated with commas, up to 5. Each one becomes its own news search, checked like the others." }),
    h("div", { class: "f-field" }, h("label", { for: "f-extra" }, "Extra words (optional)"),
      h("input", { class: "field", id: "f-extra", name: "extra_words", placeholder: "for example: robotics, Europe, video" }),
      h("small", {}, "Added to every search, so only stories that mention them are found.")),
    checks("roles", o.roles, "People to reach", ROLE_NAMES),
    radios("target", o.targets, 10, "How many accounts"),
    h("div", { class: "f-field" }, h("label", { for: "f-known" }, "Companies you already know (optional)"),
      h("textarea", { class: "field", id: "f-known", name: "known_companies", rows: 3, placeholder: "Lambda, lambda.ai\nCrusoe, crusoe.ai" }),
      h("small", {}, "One per line: name, domain. They are checked like every other account."))),
    h("aside", { class: "f-aside", "aria-label": "This search" },
      h("h2", {}, "This search"), summary, cost,
      h("button", { class: "btn primary", type: "submit" }, "Run search"), err,
      h("p", { class: "fine" }, "Nothing is spent until you click Run search. Drafts only: nothing is sent.")));
  const read = () => {
    const fd = new FormData(form);
    return { lane: fd.get("lane"), name: fd.get("name") || "", region: fd.get("region"),
      account_types: fd.getAll("account_types"), signals: fd.getAll("signals"), roles: fd.getAll("roles"),
      other_account_types: fd.get("other_account_types") || "", other_signals: fd.get("other_signals") || "",
      extra_words: fd.get("extra_words") || "", target: Number(fd.get("target")), known_companies: fd.get("known_companies") || "" };
  };
  const typedCount = (t) => t.split(/[,\n]/).map((x) => x.trim()).filter(Boolean).length;
  const drawSummary = (f) => {
    const rows = [["Looking for", LANE_NAMES[f.lane]], ["Where", f.region],
      ["Account types", f.account_types.length + typedCount(f.other_account_types)],
      ["Signals", f.signals.length + typedCount(f.other_signals)], ["People per account", f.roles.length],
      ["Accounts", f.target], ["Known companies", typedCount(f.known_companies.replace(/,[^\n]*/g, ""))]];
    summary.replaceChildren(...rows.flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, String(v))]));
  };
  const estimate = async () => {
    const f = read();
    drawSummary(f);
    try {
      const r = await api("/api/searches/estimate", { method: "POST", body: f });
      cost.replaceChildren(h("b", {}, `~${r.searches}`), "web searches this will use");
      err.textContent = "";
    } catch (e) { cost.replaceChildren(); err.textContent = e.message; }
  };
  let typing;
  form.addEventListener("input", (ev) => {
    if (ev.target.type !== "text" && ev.target.tagName !== "TEXTAREA") return;
    clearTimeout(typing); typing = setTimeout(estimate, 500);
  });
  form.addEventListener("change", (ev) => {
    if (ev.target.name === "lane") { showNewSearch(ev.target.value); return; }
    estimate();
  });
  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const btn = form.querySelector("button[type=submit]");
    btn.disabled = true;
    try {
      const r = await api("/api/searches", { method: "POST", body: read() });
      toast(`Search started: ${r.name}`);
      await loadSearches();
      location.hash = `#/starting/${r.job}`;
    } catch (e) { err.textContent = e.message; btn.disabled = false; }
  });
  view().replaceChildren(h("div", { class: "page" }, h("h1", {}, "New search"),
    h("p", { class: "lede" }, "Say who you are looking for. The system finds companies with a recent reason to talk (a funding round, a launch, a deal, hiring), checks every fact against its source, finds the people to reach, ranks the accounts and drafts the outreach. Nothing is sent."),
    form));
  estimate();
}

async function showStarting(job) {
  markNav(`job-${job}`);
  const page = h("div", { class: "page" }, h("h1", {}, "Starting the search"),
    h("p", { class: "lede" }, "Setting up the run. The results page opens on its own in a moment."));
  const log = h("pre", { class: "log" }, "");
  page.append(log);
  view().replaceChildren(page);
  const poll = async () => {
    if (location.hash !== `#/starting/${job}`) return;
    const j = await api(`/api/searches/job/${job}`);
    if (j.run_id) { await loadSearches(); location.hash = `#/search/${j.run_id}`; return; }
    log.textContent = j.log || "";
    if (j.state !== "running") { page.querySelector(".lede").textContent = "The search stopped before it started. The log below says why."; return; }
    setTimeout(poll, 1500);
  };
  poll();
}

// ---------- a search and its accounts ----------
function progressStrip(s) {
  const at = STAGES.findIndex(([k]) => k === s.stage);
  const done = s.stage === "done" || (at < 0 && s.ranked > 0);
  return h("ol", { class: "progress", "aria-label": "Progress" }, STAGES.map(([k, label], i) => {
    const st = done || i < at ? "done" : i === at ? (s.state === "running" ? "now" : "stuck") : "";
    return h("li", { class: st }, label);
  }));
}

async function showSearch(runId, accountId) {
  markNav(`search-${runId}`);
  let s = await api(`/api/searches/${runId}`);
  const [rows, review] = await Promise.all([api(`/api/runs/${runId}/accounts`), api(`/api/runs/${runId}/review`)]);
  const lane = s.lane;
  const statsOf = (x) => [h("div", {}, h("b", {}, x.found), h("span", {}, "found")),
    h("div", {}, h("b", {}, x.checked), h("span", {}, "passed checks")),
    h("div", {}, h("b", {}, x.ranked), h("span", {}, "ranked"))];
  const counts = h("div", { class: "stats" }, statsOf(s));
  const strip = h("div", {}, progressStrip(s));
  const status = h("div", {});
  const drawStatus = () => {
    status.replaceChildren(
      s.state === "running" ? h("p", { class: "note live" }, "Running: results appear here as each step finishes.") : "",
      s.state === "stopped" && s.stage !== "done" ? h("div", { class: "stopped" },
        h("p", { class: "warn-text" }, "This search stopped before it finished. Nothing found is lost."),
        s.log ? h("pre", { class: "log" }, s.log) : "",
        h("button", { class: "btn", onclick: async () => {
          try { await api("/api/jobs", { method: "POST", body: { action: "resume", run_id: runId } }); toast("Continuing the search."); showSearch(runId, accountId); }
          catch (e) { toast(e.message); }
        } }, "Continue")) : "");
  };
  drawStatus();
  const list = h("div", { class: "list" },
    h("div", { class: "list-head" },
      h("div", {}, h("h1", {}, s.name),
        h("p", { class: "s-sub" }, [LANE_NAMES[lane], s.region, new Date(s.started_at).toLocaleDateString(undefined, { day: "numeric", month: "short" })].join(", ")),
        counts, strip, status)),
    rows.map((r) => h("a", { class: `row${r.id === accountId ? " on" : ""}`, href: `#/search/${runId}/${r.id}` },
      h("span", { class: "rank" }, r.rank),
      h("div", {},
        h("div", { class: "row-name" }, r.name),
        h("div", { class: "row-why" }, r.why[0] || "Seed account, no checked signal"),
        h("div", { class: "row-meta" },
          r.priority && h("span", { class: `tag ${r.priority}` }, r.priority),
          h("span", { class: `tag ${r.status.replace(" ", "-")}` }, r.status),
          r.primary && h("span", { class: "tag" }, r.primary))))),
    review.length ? h("details", { class: "review" },
      h("summary", {}, `Needs review (${review.length})`),
      h("ul", {}, review.map((x) => h("li", {}, h("b", {}, x.name), `: ${x.reason}`)))) : null);
  const detail = h("div", { class: "detail" });
  view().replaceChildren(h("div", { class: "split" }, list, detail));
  const target = accountId || rows[0]?.id;
  if (target) await renderAccount(detail, target, runId);
  else detail.append(h("div", { class: "empty" }, s.state === "running"
    ? "Accounts appear here once they are found, checked and ranked. A search of 10 takes about 5 to 15 minutes."
    : "No ranked accounts in this search."));
  if (s.state === "running") {
    clearTimeout(showSearch.timer);
    const here = location.hash;
    const poll = async () => {
      if (location.hash !== here) return;
      const next = await api(`/api/searches/${runId}`);
      const changed = next.ranked !== s.ranked || next.state !== s.state || next.drafted !== s.drafted;
      s = next;
      strip.replaceChildren(progressStrip(s));
      counts.replaceChildren(...statsOf(s));
      if (changed) { await loadSearches(); showSearch(runId, accountId); return; }
      showSearch.timer = setTimeout(poll, 3000);
    };
    showSearch.timer = setTimeout(poll, 3000);
  }
}

async function renderAccount(box, id, runId) {
  const a = await api(`/api/accounts/${id}`);
  const seq = a.people.flatMap((p) => p.messages.filter((m) => m.kind === "sequence"));
  const pending = seq.filter((m) => !m.sent && !m.cancelled);
  const approved = pending.length > 0 && pending.every((m) => m.approved);

  const approveBtn = h("button", {
    class: `btn ${approved ? "quiet" : "primary"}`, disabled: pending.length === 0,
    onclick: async () => {
      await api(`/api/accounts/${id}/approve`, { method: "POST", body: { approved: !approved } });
      toast(approved ? "Approval removed." : "Sequence approved. It sends when you run follow-ups.");
      await loadSearches();
      await showSearch(runId, id);
    } }, pending.length === 0 ? "No unsent steps" : approved ? "Remove approval" : "Approve sequence");

  const parts = Object.entries(a.breakdown || {});

  const LABEL = { demand: "Demand", fit: "Fit", timing: "Timing", contact: "Contact", reach: "Reach" };
  box.replaceChildren(
    h("div", { class: "d-head" },
      h("div", { class: "d-rank", "aria-label": `Rank ${a.rank}` }, a.rank),
      h("div", {},
        h("h1", {}, a.name),
        h("div", { class: "d-sub" }, [a.type && nice(a.type), a.priority && `${a.priority} priority`]
          .filter(Boolean).join(", "), a.website ? [". ", link(a.website, a.website.replace(/^https?:\/\//, ""))] : null)),
      h("div", { class: "d-actions" }, approveBtn)),
    parts.length ? h("div", { class: "rack", style: `--bays:${parts.length}`, role: "img",
      "aria-label": `Score ${a.score}: ` + parts.map(([k, v]) => `${k} ${v.toFixed(2)}`).join(", ") },
      parts.map(([k, v]) => h("div", { class: `bay${v < 0.5 ? " weak" : ""}` },
        h("div", { class: "bay-slot" }, h("div", { class: "bay-fill", style: `height:${Math.round(v * 100)}%` })),
        h("div", { class: "bay-label" }, h("b", {}, v.toFixed(2)), LABEL[k] || nice(k)))),
      h("div", { class: "rack-total" }, h("b", {}, a.score.toFixed(2)), h("span", {}, "score"))) : "",
    h("section", {}, h("h2", {}, "Why now"), signalsBlock(a)),
    h("section", {}, h("h2", {}, "People and their sequence"), peopleBlock(a)),
    a.events.some((e) => e.type.endsWith("dropped")) ? h("section", {}, h("h2", {}, "Dropped by the claims check"),
      h("ul", {}, a.events.filter((e) => e.type.endsWith("dropped")).map((e) =>
        h("li", { class: "warn-text" }, `${e.payload.contact || "answer"}: ${(e.payload.claims || []).join("; ")}`)))) : "",
    a.brief ? h("section", {}, h("details", { class: "brief" }, h("summary", {}, "Brief file"),
      h("div", { class: "brief-body" }, renderBrief(a.brief)))) : "");
}

function signalsBlock(a) {
  const ev = a.evidence.filter((e) => e.field.startsWith("signal:") && e.verified);
  if (!ev.length) return h("p", { class: "note" }, "No checked signal: this is a seed account. Check it by hand.");
  return ev.slice(0, 6).map((e) => h("div", { class: "signal" },
    h("div", { class: "signal-line" }, h("span", { class: "signal-kind" }, SIGNAL_NAMES[e.field.slice(7)] || nice(e.field.slice(7))), e.value),
    e.quote ? h("blockquote", {}, e.quote) : null,
    h("div", { class: "source" }, e.date ? `${e.date}, ` : "date not found, ", link(e.source_url))));
}

function peopleBlock(a) {
  if (!a.people.length) return h("p", { class: "note" }, "No named person found.");
  const pick = state.person[a.id] && a.people.find((p) => p.id === state.person[a.id]) ? state.person[a.id] : a.people[0].id;
  const box = h("div", {});
  const draw = (pid) => {
    state.person[a.id] = pid;
    const p = a.people.find((x) => x.id === pid);
    box.replaceChildren(
      h("div", { class: "people-tabs", role: "tablist" }, a.people.map((x) =>
        h("button", { class: `ptab${x.id === pid ? " on" : ""}`, role: "tab", "aria-selected": String(x.id === pid),
          onclick: () => draw(x.id) }, x.name, h("small", {}, `${x.title || "title unknown"} (${x.role})`)))),
      h("div", { class: "row-meta", style: "margin-bottom:16px" },
        p.one_source && h("span", { class: "tag warn" }, "1 source"),
        !p.title_current && h("span", { class: "tag warn" }, "check title"),
        p.email ? h("span", { class: "tag" }, p.email) : h("span", { class: "tag" }, "no email found"),
        p.linkedin_url && link(p.linkedin_url, "LinkedIn profile")),
      p.messages.length ? h("div", { class: "timeline" }, p.messages.map((m) => stepBlock(m)))
        : h("p", { class: "note" }, "No drafts for this person (the claims check may have dropped them)."));
  };
  draw(pick);
  return box;
}

function stepBlock(m) {
  const cls = m.kind === "reply" ? "reply" : m.sent ? "sent" : m.approved ? "ok" : "";
  const state_ = m.sent ? "sent" : m.cancelled ? "stopped" : m.approved ? "approved" : "draft";
  const card = h("div", { class: "step-card" });
  const show = () => card.replaceChildren(
    h("div", { class: "step-top" },
      h("span", { class: "step-channel" }, m.kind === "reply" ? `Answer by ${CHANNEL[m.channel].toLowerCase()}` : CHANNEL[m.channel]),
      h("span", { class: `tag ${state_ === "approved" ? "approved" : state_ === "sent" ? "contacted" : ""}` }, state_)),
    m.subject ? h("div", { class: "step-subject" }, m.subject) : "",
    h("div", { class: "step-body" }, m.body),
    !m.sent ? h("div", { class: "step-tools" }, h("button", { class: "btn quiet", onclick: edit }, "Edit")) : "");
  const edit = () => {
    const subj = m.channel === "email" ? h("input", { value: m.subject, "aria-label": "Subject" }) : null;
    const subjNode = subj || "";
    const body = h("textarea", { "aria-label": "Message" });
    body.value = m.body;
    card.replaceChildren(subjNode, body, h("div", { class: "step-tools" },
      h("button", { class: "btn primary", onclick: async () => {
        try {
          const r = await api(`/api/messages/${m.id}`, { method: "PUT", body: { subject: subj?.value, body: body.value } });
          m.body = r.body; if (subj) m.subject = subj.value;
          toast("Saved. Marked as edited by hand.");
          show();
        } catch (e) { toast(e.message); }
      } }, "Save"),
      h("button", { class: "btn quiet", onclick: show }, "Cancel")));
    body.focus();
  };
  show();
  return h("div", { class: `step ${cls}` },
    h("div", { class: "step-day" }, m.kind === "reply" ? [h("span", {}, "reply"), h("b", {}, "re")]
      : [h("span", {}, "day"), h("b", {}, m.step)]),
    card);
}

function renderBrief(md) {
  const out = [];
  let ul = null;
  for (const line of md.split(/\r?\n/)) {
    if (/^#{1,2} /.test(line)) { ul = null; out.push(h(line.startsWith("## ") ? "h2" : "h1", {}, line.replace(/^#+ /, ""))); }
    else if (/^- /.test(line)) { if (!ul) { ul = h("ul", {}); out.push(ul); } ul.append(h("li", {}, linkify(line.slice(2)))); }
    else if (line.trim()) { ul = null; out.push(h("p", {}, linkify(line))); }
  }
  return out;
}

function linkify(text) {
  const parts = text.split(/(https?:\/\/[^\s)]+)/g);
  return parts.map((p) => (/^https?:\/\//.test(p) ? link(p) : p));
}

// ---------- replies ----------
async function showReplies() {
  markNav("replies");
  const all = [];
  for (const l of state.searches) {
    for (const r of await api(`/api/runs/${l.run_id}/replies`)) all.push({ ...r, lane: l.lane, run_id: l.run_id });
  }
  const page = h("div", { class: "page" }, h("h1", {}, "Replies"),
    h("p", { class: "lede" }, "Each reply is sorted and, where it needs an answer, a draft is waiting. Approve an answer and it goes out the next time follow-ups run (safe mode). Interested people get your booking link."));
  if (!all.length) page.append(h("p", { class: "note" }, "No replies yet. They appear here after follow-ups run and someone writes back."));
  for (const r of all) page.append(replyBlock(r));
  view().replaceChildren(page);
}

function replyBlock(r) {
  const d = r.draft;
  const body = d ? h("textarea", { class: "field", rows: 7, "aria-label": "Answer" }) : null;
  if (body) body.value = d.body;
  return h("div", { class: "reply" },
    h("div", {},
      h("div", { class: "reply-who" }, r.person || "Someone", ` at ${r.account}`),
      h("div", { class: "row-meta" }, h("span", { class: `tag ${r.kind}` }, KIND[r.kind] || r.kind),
        h("span", { class: "tag" }, LANE_NAMES[r.lane]), r.booked && h("span", { class: "tag meeting-booked" }, "meeting booked")),
      h("p", { class: "note" }, r.summary),
      h("a", { href: `#/search/${r.run_id}/${r.account_id}` }, "Open account")),
    h("div", {},
      r.their_text ? h("blockquote", {}, r.their_text) : null,
      d ? [h("h3", { style: "margin:16px 0 6px" }, "Your answer"), body,
        d.body.includes("[BOOKING LINK]") ? h("p", { class: "warn-text" }, "Set BOOKING_URL in .env: this answer will not send while it holds [BOOKING LINK].") : null]
        : h("p", { class: "note" }, r.kind === "out_of_office" ? "Away message: the sequence carries on." : "No answer needed."),
      h("div", { class: "reply-tools" },
        d && !d.sent ? h("button", { class: "btn quiet", onclick: async () => {
          try { await api(`/api/messages/${d.id}`, { method: "PUT", body: { body: body.value } }); toast("Answer saved."); }
          catch (e) { toast(e.message); }
        } }, "Save edit") : null,
        d && !d.sent ? h("button", { class: `btn ${d.approved ? "quiet" : "primary"}`, onclick: async () => {
          await api(`/api/messages/${d.id}/approve`, { method: "POST", body: { approved: !d.approved } });
          toast(d.approved ? "Approval removed." : "Answer approved. It sends when follow-ups run.");
          showReplies();
        } }, d.approved ? "Remove approval" : "Approve answer") : null,
        d?.sent ? h("span", { class: "tag contacted" }, "answer sent") : null,
        !r.booked ? h("button", { class: "btn", onclick: async () => {
          await api(`/api/runs/${r.run_id}/booked`, { method: "POST", body: { account: r.account } });
          toast("Meeting marked as booked."); await loadSearches(); showReplies();
        } }, "Mark meeting booked") : null)));
}

// ---------- funnel ----------
async function showFunnel() {
  markNav("funnel");
  const f = await api("/api/funnel");
  const stages = f.columns.slice(1, -2);
  const page = h("div", { class: "page" }, h("h1", {}, "Funnel"),
    h("p", { class: "lede" }, "Accounts at each stage, per lane, from the first search to a booked meeting. Rates are counted against accounts contacted."));
  for (const row of f.rows) {
    const nums = row.slice(1, -2).map(Number);
    const top = nums[0] || 1;
    page.append(h("div", { class: "fun-lane" }, h("h2", {}, LANE_NAMES[row[0]] || row[0]),
      stages.map((s, i) => h("div", { class: "fun-row" }, h("label", {}, s),
        h("div", { class: "fun-bar", role: "img", "aria-label": `${s}: ${nums[i]}` },
          h("span", { style: `width:${(100 * nums[i]) / top}%` })),
        h("span", { class: "fun-n" }, nums[i]))),
      h("div", { class: "rates" }, h("div", {}, h("b", {}, row.at(-2)), "reply rate"),
        h("div", {}, h("b", {}, row.at(-1)), "meeting rate"))));
  }
  page.append(h("p", {}, h("a", { href: "/api/excel" }, "Download everything as Excel")));
  view().replaceChildren(page);
}

// ---------- runs ----------
async function showRuns() {
  markNav("runs");
  const laneSel = h("select", { class: "field", "aria-label": "Lane" },
    Object.entries(LANE_NAMES).map(([k, v]) => h("option", { value: k }, v)));
  const target = h("input", { class: "field", type: "number", min: 1, max: 50, value: 15, "aria-label": "How many accounts to rank" });
  const runSel = () => h("select", { class: "field", "aria-label": "Search" },
    state.searches.map((l) => h("option", { value: l.run_id }, `${l.name} (${l.run_id})`)));
  const resumeSel = runSel(), followSel = runSel();
  const start = async (body) => {
    try { const j = await api("/api/jobs", { method: "POST", body }); toast(`Started: bdagent ${j.args.join(" ")}`); drawJobs(); }
    catch (e) { toast(e.message); }
  };
  const jobsBox = h("div", {});
  const page = h("div", { class: "page" }, h("h1", {}, "Runs"),
    h("p", { class: "lede" }, "Start or continue a lane, or send what is due. Follow-ups started here always run in safe mode: every message goes to your TEST_EMAIL and TEST_LINKEDIN_URL."),
    h("div", { class: "jobs-form" },
      h("div", { class: "job-box" }, h("h2", {}, "New lane run"),
        h("p", {}, "Find, read, check, rank and draft, using the lane's reviewed seed list. Uses Serper searches and Gemini."),
        h("div", { class: "inline" }, laneSel, target),
        h("button", { class: "btn primary", onclick: () => start({ action: "run", lane: laneSel.value, target: Number(target.value) }) }, "Start run")),
      h("div", { class: "job-box" }, h("h2", {}, "Continue a run"),
        h("p", {}, "After a stop (out of searches, a busy LLM), carry on from where it stopped. Nothing found is lost."),
        h("div", { class: "inline" }, resumeSel),
        h("button", { class: "btn", disabled: !state.searches.length, onclick: () => start({ action: "resume", run_id: resumeSel.value }) }, "Continue")),
      h("div", { class: "job-box" }, h("h2", {}, "Send what is due"),
        h("p", {}, "Checks replies, sorts them, drafts answers, then sends approved steps that are due. Safe mode only."),
        h("div", { class: "inline" }, followSel),
        h("button", { class: "btn", disabled: !state.searches.length, onclick: () => start({ action: "followup", run_id: followSel.value }) }, "Run follow-ups"))),
    h("h2", { style: "margin:34px 0 6px" }, "Jobs started from this screen"), jobsBox);
  view().replaceChildren(page);
  const drawJobs = async () => {
    const jobs = await api("/api/jobs");
    jobsBox.replaceChildren(...(jobs.length ? jobs.map((j) => h("div", { class: "job" },
      h("div", { class: "row-meta" }, h("b", {}, `bdagent ${j.args.join(" ")}`),
        h("span", { class: `tag ${j.state === "running" ? "approved" : j.state === "finished" ? "" : "warn"}` }, j.state)),
      h("pre", {}, j.log || "Starting..."))) : [h("p", { class: "note" }, "None yet.")]));
    clearTimeout(showRuns.timer);
    if (jobs.some((j) => j.state === "running") && location.hash === "#/runs") {
      showRuns.timer = setTimeout(async () => { await drawJobs(); }, 3000);
    } else if (jobs.length) { loadSearches(); }
  };
  drawJobs();
}

// ---------- router ----------
async function route() {
  const parts = location.hash.replace(/^#\/?/, "").split("/");
  try {
    if (parts[0] === "new") await showNewSearch();
    else if (parts[0] === "starting" && parts[1]) await showStarting(parts[1]);
    else if (parts[0] === "search" && parts[1]) await showSearch(parts[1], parts[2]);
    else if (parts[0] === "lane" && parts[1]) {
      const s = state.searches.find((x) => x.lane === parts[1]);
      location.hash = s ? `#/search/${s.run_id}${parts[2] ? `/${parts[2]}` : ""}` : "#/new";
    }
    else if (parts[0] === "replies") await showReplies();
    else if (parts[0] === "funnel") await showFunnel();
    else if (parts[0] === "runs") await showRuns();
    else location.hash = "#/new";
  } catch (e) {
    view().replaceChildren(h("div", { class: "empty" }, `Something went wrong: ${e.message}`));
  }
}

async function start() {
  const me = await api("/api/me");
  if (!me.signed_in) { showSignin(); return; }
  document.getElementById("signin").hidden = true;
  document.getElementById("shell").hidden = false;
  await loadSearches();
  loadReplyCount();
  route();
}

window.addEventListener("hashchange", () => { if (!document.getElementById("shell").hidden) route(); });
start();
