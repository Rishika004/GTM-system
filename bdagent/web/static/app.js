// Curiosity AI GTM console. Plain DOM building (textContent everywhere: page text never becomes HTML).
"use strict";

const LANE_NAMES = { buyers: "Buyers", investors: "Investors", partners: "Partners" };
const CHANNEL = { email: "Email", linkedin_invite: "LinkedIn invite", linkedin_dm: "LinkedIn message" };
const KIND = { interested: "Interested", question: "Question", referral: "Referral", not_now: "Not now",
  not_interested: "Not interested", out_of_office: "Out of office" };
const state = { lanes: [], person: {} };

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
const laneRun = (lane) => state.lanes.find((l) => l.lane === lane);

// ---------- rail ----------
async function loadLanes() {
  state.lanes = await api("/api/lanes");
  const box = document.getElementById("lane-links");
  box.replaceChildren(...state.lanes.map((l) =>
    h("a", { href: `#/lane/${l.lane}`, "data-nav": `lane-${l.lane}` }, LANE_NAMES[l.lane] || l.lane,
      h("span", { class: "count" }, l.funnel["Ranked"]))));
  if (!state.lanes.length) box.append(h("p", { class: "note" }, "No runs yet. Start one under Runs."));
  let replies = 0;
  for (const l of state.lanes) replies += l.funnel["Replied"];
  document.getElementById("reply-count").textContent = replies || "";
}

function markNav(key) {
  document.querySelectorAll(".rail a").forEach((a) => a.classList.toggle("on", a.dataset.nav === key));
}

// ---------- accounts ----------
async function showLane(lane, accountId) {
  markNav(`lane-${lane}`);
  const run = laneRun(lane);
  if (!run) { view().replaceChildren(h("div", { class: "empty" }, "No run for this lane yet.")); return; }
  const [rows, review] = await Promise.all([api(`/api/runs/${run.run_id}/accounts`), api(`/api/runs/${run.run_id}/review`)]);
  const list = h("div", { class: "list" },
    h("div", { class: "list-head" },
      h("div", {}, h("h1", {}, LANE_NAMES[lane]),
        h("p", {}, `${rows.length} ranked of ${run.funnel["Accounts found"]} found`))),
    rows.map((r) => h("a", { class: `row${r.id === accountId ? " on" : ""}`, href: `#/lane/${lane}/${r.id}` },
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
  if (target) await renderAccount(detail, target, lane);
  else detail.append(h("div", { class: "empty" }, "No ranked accounts in this run."));
}

async function renderAccount(box, id, lane) {
  const a = await api(`/api/accounts/${id}`);
  const seq = a.people.flatMap((p) => p.messages.filter((m) => m.kind === "sequence"));
  const pending = seq.filter((m) => !m.sent && !m.cancelled);
  const approved = pending.length > 0 && pending.every((m) => m.approved);

  const approveBtn = h("button", {
    class: `btn ${approved ? "quiet" : "primary"}`, disabled: pending.length === 0,
    onclick: async () => {
      await api(`/api/accounts/${id}/approve`, { method: "POST", body: { approved: !approved } });
      toast(approved ? "Approval removed." : "Sequence approved. It sends when you run follow-ups.");
      await refreshLane(lane, id);
    } }, pending.length === 0 ? "No unsent steps" : approved ? "Remove approval" : "Approve sequence");

  const parts = Object.entries(a.breakdown || {});
  const total = parts.reduce((s, [, v]) => s + v, 0) || 1;

  box.replaceChildren(
    h("div", { class: "d-head" },
      h("div", {},
        h("h1", {}, `${a.rank}. ${a.name}`),
        h("div", { class: "d-sub" }, [a.type, a.priority && `${a.priority} priority`, `score ${a.score}`]
          .filter(Boolean).join(", "), a.website ? [". ", link(a.website, a.website.replace(/^https?:\/\//, ""))] : null)),
      h("div", { class: "d-actions" }, approveBtn)),
    parts.length ? h("div", {},
      h("div", { class: "score", "aria-hidden": "true" },
        parts.map(([, v]) => h("span", { style: `flex:${Math.max(v / total, 0.02)}` }))),
      h("div", { class: "score-legend" }, parts.map(([k, v]) => h("span", {}, `${k} `, h("b", {}, v.toFixed(2)))))) : "",
    h("section", {}, h("h2", {}, "Why now"), signalsBlock(a)),
    h("section", {}, h("h2", {}, "People and their sequence"), peopleBlock(a, lane)),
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
    h("div", { class: "signal-line" }, `${e.field.slice(7).replace(/_/g, " ")}: ${e.value}`),
    e.quote ? h("blockquote", {}, e.quote) : null,
    h("div", { class: "source" }, e.date ? `${e.date}, ` : "date not found, ", link(e.source_url))));
}

function peopleBlock(a, lane) {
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
      p.messages.length ? h("div", { class: "timeline" }, p.messages.map((m) => stepBlock(m, a, lane)))
        : h("p", { class: "note" }, "No drafts for this person (the claims check may have dropped them)."));
  };
  draw(pick);
  return box;
}

function stepBlock(m, a, lane) {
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

async function refreshLane(lane, id) {
  await loadLanes();
  await showLane(lane, id);
}

// ---------- replies ----------
async function showReplies() {
  markNav("replies");
  const all = [];
  for (const l of state.lanes) {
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
      h("a", { href: `#/lane/${r.lane}/${r.account_id}` }, "Open account")),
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
          toast("Meeting marked as booked."); await loadLanes(); showReplies();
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
  const runSel = () => h("select", { class: "field", "aria-label": "Run" },
    state.lanes.map((l) => h("option", { value: l.run_id }, `${LANE_NAMES[l.lane]} (run ${l.run_id})`)));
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
        h("button", { class: "btn", disabled: !state.lanes.length, onclick: () => start({ action: "resume", run_id: resumeSel.value }) }, "Continue")),
      h("div", { class: "job-box" }, h("h2", {}, "Send what is due"),
        h("p", {}, "Checks replies, sorts them, drafts answers, then sends approved steps that are due. Safe mode only."),
        h("div", { class: "inline" }, followSel),
        h("button", { class: "btn", disabled: !state.lanes.length, onclick: () => start({ action: "followup", run_id: followSel.value }) }, "Run follow-ups"))),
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
    } else if (jobs.length) { loadLanes(); }
  };
  drawJobs();
}

// ---------- router ----------
async function route() {
  const parts = location.hash.replace(/^#\/?/, "").split("/");
  try {
    if (parts[0] === "lane" && parts[1]) await showLane(parts[1], parts[2]);
    else if (parts[0] === "replies") await showReplies();
    else if (parts[0] === "funnel") await showFunnel();
    else if (parts[0] === "runs") await showRuns();
    else if (state.lanes.length) location.hash = `#/lane/${state.lanes[0].lane}`;
    else await showRuns();
  } catch (e) {
    view().replaceChildren(h("div", { class: "empty" }, `Something went wrong: ${e.message}`));
  }
}

window.addEventListener("hashchange", route);
loadLanes().then(route);
