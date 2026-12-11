// KIRO Pro window logic. Talks to Python through window.pywebview.api; Python pushes events to window.kiroEvent.
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => Array.from(el.querySelectorAll(s));
const api = () => window.pywebview.api;
const turns = {};            // task_id -> {el, parts}
let currentTask = null;
let busy = false;

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
}

function md(text) {
  const blocks = String(text ?? "").split(/```/);
  return blocks.map((b, i) => {
    if (i % 2 === 1) return `<pre><code>${esc(b.replace(/^\w*\n/, ""))}</code></pre>`;
    const lines = esc(b).split("\n");
    let html = "", list = null;
    const inline = s => s.replace(/`([^`]+)`/g, "<code>$1</code>").replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>");
    for (const ln of lines) {
      const ul = ln.match(/^\s*[-*]\s+(.*)/), ol = ln.match(/^\s*\d+[.)]\s+(.*)/);
      if (ul || ol) {
        const tag = ul ? "ul" : "ol";
        if (list !== tag) { if (list) html += `</${list}>`; html += `<${tag}>`; list = tag; }
        html += `<li>${inline((ul || ol)[1])}</li>`;
      } else {
        if (list) { html += `</${list}>`; list = null; }
        if (ln.trim().startsWith("#")) html += `<p><b>${inline(ln.replace(/^#+\s*/, ""))}</b></p>`;
        else if (ln.trim()) html += `<p>${inline(ln)}</p>`;
      }
    }
    if (list) html += `</${list}>`;
    return html;
  }).join("");
}

function scrollChat() { const c = $("#chat"); c.scrollTop = c.scrollHeight; }

// ---------------- navigation ----------------
$$(".nav").forEach(b => b.addEventListener("click", () => showView(b.dataset.view)));
function showView(name) {
  $$(".nav").forEach(b => b.classList.toggle("active", b.dataset.view === name));
  $$(".view").forEach(v => v.classList.toggle("hidden", v.id !== `view-${name}`));
  if (name === "memory") loadMemory();
  if (name === "history") loadHistory();
  if (name === "analytics") loadAnalytics();
  if (name === "changes") loadChanges();
  if (name === "settings") loadSettings();
}

// ---------------- chat ----------------
function setBusy(b) {
  busy = b;
  $("#sendBtn").classList.toggle("hidden", b);
  $("#stopBtn").classList.toggle("hidden", !b);
  $("#modelPick").disabled = b;
  $("#effortPick").disabled = b;
  if (!b) $("#statusText").textContent = "";
}

// ---------------- model + effort pickers ----------------
let models = [];
const effortHelp = {low: "fastest, cheapest", medium: "balanced", high: "recommended for tasks",
                    xhigh: "very thorough", max: "slowest, most expensive"};

function fillEfforts(sel, modelId, current) {
  const m = models.find(x => x.id === modelId);
  const efforts = m ? m.efforts : ["low", "medium", "high", "xhigh", "max"];
  sel.innerHTML = efforts.map(e => `<option value="${e}" ${e === current ? "selected" : ""}>${e} (${effortHelp[e] || ""})</option>`).join("");
  if (!efforts.includes(current)) sel.value = efforts.includes("high") ? "high" : efforts[efforts.length - 1];
}

function showPickInfo() {
  const m = models.find(x => x.id === $("#modelPick").value);
  $("#pickInfo").textContent = m ? [m.note, m.price].filter(Boolean).join(" · ") : "";
}

function setModelLabel(model, effort) { $("#modelLabel").textContent = `${model} · effort ${effort}`; }

async function loadModels() {
  const r = await api().list_models();
  models = r.models;
  const opts = models.map(m => `<option value="${m.id}">${esc(m.name)}</option>`).join("");
  $("#modelPick").innerHTML = opts;
  $("#s_model").innerHTML = opts;
  $("#modelPick").value = r.model;
  $("#s_model").value = r.model;
  fillEfforts($("#effortPick"), r.model, r.effort);
  fillEfforts($("#s_effort"), r.model, r.effort);
  setModelLabel(r.model, r.effort);
  showPickInfo();
}

function addNotice(text) {
  const n = document.createElement("div");
  n.className = "notice";
  n.textContent = text;
  $("#chat").appendChild(n);
  scrollChat();
}

async function applyModel(model, effort) {
  const r = await api().set_model(model, effort);
  if (!r.ok) { alert(r.message); return loadModels(); }
  setModelLabel(r.model, r.effort);
  $("#s_model").value = r.model;
  fillEfforts($("#s_effort"), r.model, r.effort);
  fillEfforts($("#effortPick"), r.model, r.effort);
  showPickInfo();
  if (r.new_chat) {
    await startNewChat(`Model changed to ${r.model} (effort ${r.effort}). New chat started; lessons and preferences are kept.`);
  } else {
    addNotice(`Effort changed to ${r.effort}.`);
  }
}

$("#modelPick").addEventListener("change", () => {
  const model = $("#modelPick").value;
  fillEfforts($("#effortPick"), model, $("#effortPick").value);
  applyModel(model, $("#effortPick").value);
});
$("#effortPick").addEventListener("change", () => applyModel($("#modelPick").value, $("#effortPick").value));
$("#s_model").addEventListener("change", () => fillEfforts($("#s_effort"), $("#s_model").value, $("#s_effort").value));

async function send() {
  const t = $("#input").value.trim();
  if (!t || busy) return;
  $("#input").value = "";
  await api().send(t);
}
$("#sendBtn").addEventListener("click", send);
$("#input").addEventListener("keydown", e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } });
$("#stopBtn").addEventListener("click", () => { api().stop(); $("#statusText").textContent = "Stopping..."; });
// ---------------- chats (list, open, continue, new) ----------------
let currentChat = null;
let chatList = [];

function relTime(ts) {
  const s = Date.now() / 1000 - ts;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  if (s < 172800) return "yesterday";
  return new Date(ts * 1000).toLocaleDateString(undefined, {day: "numeric", month: "short"});
}

function showChatTitle() {
  const c = chatList.find(x => x.id === currentChat);
  $("#chatTitle").textContent = c ? c.title : "New chat";
  $("#chatTitle").title = c ? c.title : "";
}

async function loadChats() {
  const r = await api().list_chats();
  chatList = r.chats;
  currentChat = r.current;
  const box = $("#chatList");
  if (!chatList.length) { box.innerHTML = `<div class="muted small pad">No chats yet. Your first task starts one.</div>`; showChatTitle(); return; }
  box.innerHTML = chatList.map(c => `
    <div class="chat-item ${c.id === currentChat ? "active" : ""}" data-id="${c.id}" tabindex="0" title="${esc(c.title)}">
      <div class="txt"><div class="t">${esc(c.title)}</div>
        <div class="m">${relTime(c.updated)} · ${c.task_count} task${c.task_count === 1 ? "" : "s"}</div></div>
      <div class="acts"><button class="icon-btn c-ren" title="Rename">✎</button>
        <button class="icon-btn c-del" title="Remove from the list">🗑</button></div>
    </div>`).join("");
  $$(".chat-item", box).forEach(el => {
    const id = Number(el.dataset.id);
    el.addEventListener("click", () => openChat(id));
    el.addEventListener("keydown", e => { if (e.key === "Enter") openChat(id); });
    $(".c-ren", el).addEventListener("click", async e => {
      e.stopPropagation();
      const c = chatList.find(x => x.id === id);
      const t = prompt("New name for this chat:", c ? c.title : "");
      if (t && t.trim()) { await api().rename_chat(id, t.trim()); loadChats(); }
    });
    $(".c-del", el).addEventListener("click", async e => {
      e.stopPropagation();
      if (!confirm("Remove this chat from the list?\nIts tasks stay in History, and lessons are kept.")) return;
      const r = await api().delete_chat(id);
      if (!r.ok) { alert(r.message); return; }
      if (r.was_current) showWelcome("New chat", "The chat was removed. Earlier lessons and preferences are still remembered.");
      loadChats();
    });
  });
  showChatTitle();
}

function showWelcome(title, text) {
  $("#chat").innerHTML = "";
  for (const k in turns) delete turns[k];
  currentTask = null;
  const div = document.createElement("div");
  div.className = "welcome";
  div.id = "welcome";
  div.innerHTML = `<h1>${esc(title)}</h1><p>${esc(text)}</p>`;
  $("#chat").appendChild(div);
  refreshAuth();
}

async function startNewChat(noticeText) {
  if (busy) { alert("KIRO is working on a task. Stop it or wait, then start a new chat."); return; }
  const r = await api().new_chat();
  if (r && r.ok === false) { alert(r.message); return; }
  showWelcome("New chat", "Earlier lessons and preferences are still remembered.");
  if (noticeText) addNotice(noticeText);
  showView("chat");
  await loadChats();
  $("#input").focus();
}
$("#newChatBtn").addEventListener("click", () => startNewChat());
$("#sideNewChat").addEventListener("click", () => startNewChat());

async function openChat(id) {
  if (busy) { alert("KIRO is working on a task. Stop it or wait, then open another chat."); return; }
  const r = await api().open_chat(id);
  if (!r.ok) { alert(r.message); return; }
  $("#chat").innerHTML = "";
  for (const k in turns) delete turns[k];
  currentTask = null;
  r.turns.forEach(renderPastTurn);
  if (r.model_changed) await loadModels();
  addNotice(r.model_changed
    ? `Continuing this chat with ${r.model}, the model it used. Type below to carry on from here.`
    : "Continuing this chat. Type below to carry on from here.");
  showView("chat");
  await loadChats();
  refreshAuth();
  scrollChat();
  $("#input").focus();
}

// "done" is only shown when the result was checked, or when the answer was text only (nothing to check)
const STATUS_TEXT = {done: "done", confirmed: "✓ correct", corrected: "corrected", unverified: "problems found",
                     unchecked: "not checked", stopped: "stopped", failed: "failed", error: "error",
                     refused: "declined", running: "running", interrupted: "interrupted"};

// What the check was worth: proven = Python found it on the PC, opinion = only Claude says so
const OUTCOME_TEXT = {proven: "✓ proven", opinion: "Claude's opinion", failed: "problems found", unchecked: "not checked",
                      waiting: "waiting for you", answer: "answered"};

function setPill(pill, status, outcome) {
  // your own verdict and interruptions come first, then what the check found
  const byOutcome = ["done", "unverified", "unchecked"].includes(status) && OUTCOME_TEXT[outcome];
  // "is-": a plain name such as "answer" would also be found when the code looks for KIRO's answer box
  pill.className = `pill is-${byOutcome ? (outcome === "failed" ? "unverified" : outcome) : status}`;
  pill.textContent = byOutcome || STATUS_TEXT[status] || status;
}

function factsHtml(facts) {
  if (!facts || !facts.length) return "";
  const icon = f => f.passed === true ? "✓" : f.passed === false ? "✗" : "?";
  const failed = facts.some(f => f.passed === false), ok = facts.filter(f => f.passed === true).length;
  const open = facts.filter(f => f.passed === null).length;
  return `<details class="facts" ${failed ? "open" : ""}><summary>Python checked ${facts.length} thing${facts.length === 1 ? "" : "s"}: ` +
    `${ok} right, ${facts.length - ok - open} wrong${open ? `, ${open} not decided` : ""}</summary>` +
    facts.map(f => `<div title="${esc(f.subject)}">${icon(f)} ${esc(f.subject.split("\\").pop())}: ${f.passed === true ? esc(f.found) : `expected ${esc(f.expected)}; found ${esc(f.found)}`}</div>`).join("") + `</details>`;
}

function checkBox(c) {
  const div = document.createElement("div");
  const facts = factsHtml(c.facts), problems = (c.problems || []).map(p => "• " + esc(p)).join("<br>");
  // checks saved by older versions have no outcome: they were Claude's opinion
  const kind = c.outcome || (c.checker_error ? "unchecked" : !c.verified ? "failed" : c.waiting_for_user ? "waiting" : "opinion");
  const [cls, text] = {
    proven: ["ok", "✓ Proven: Python found the result on your PC, and Claude agrees that it is what you asked for."],
    opinion: ["opinion", "Claude thinks this is right. Python had nothing to check here, so look at it yourself."],
    waiting: ["opinion", "Not finished: KIRO is waiting for you, or you said no to an action."],
    failed: ["bad", `Problems found:<br>${problems}`],
    unchecked: ["warn", `This result was NOT checked: ${problems}<br>Please look at it yourself.`],
  }[kind] || ["opinion", esc(kind)];
  div.className = `check ${cls}`;
  div.innerHTML = text + facts;
  return div;
}

function renderPastTurn(t) {
  const tt = newTurn(t.id, t.text, t.parent_id);
  const el = tt.el;
  const pill = $(".pill", el);
  const status = t.status === "running" ? "interrupted" : t.status;
  setPill(pill, status, t.outcome);
  if (t.steps.length) {
    const s = $(".steps", el); s.classList.remove("hidden");
    s.innerHTML = `<details><summary>${t.steps.length} step${t.steps.length === 1 ? "" : "s"}</summary>` +
      t.steps.map(x => {
        const icon = x.decision === "web" ? "🌐" : x.ok ? "✓" : (x.decision === "blocked" ? "⛔" : x.decision === "denied" ? "✗" : "!");
        const extra = ["blocked", "denied", "approved"].includes(x.decision) ? ` (${x.decision})` : "";
        return `<div class="step ${x.ok ? "ok" : "bad"}"><span class="icon">${icon}</span><div><div>${esc(x.tool.replace(/_/g, " "))}${extra}</div>` +
               (x.preview ? `<div class="prev">${esc(x.preview)}</div>` : "") + `</div></div>`;
      }).join("") + `</details>`;
  }
  if (t.check && t.check.problems) $(".checks", el).appendChild(checkBox(t.check));
  $(".answer", el).innerHTML = md(t.final || (t.status === "running" ? "(KIRO was closed before this task finished.)" : ""));
  const fb = $(".feedback", el);
  if (t.status === "confirmed") { fb.classList.remove("hidden"); fb.innerHTML = `<span class="muted small">You marked this correct.</span>`; }
  else if (t.status === "corrected") {
    if (t.rating_source === "chat") showTypedCorrection(tt, t.id);
    else { fb.classList.remove("hidden"); fb.innerHTML = `<span class="muted small">You corrected this (see below).</span>`; }
  }
  else if (!["error", "refused", "running", "interrupted"].includes(t.status)) renderFeedback(tt, t.id, t.status);
}

function newTurn(taskId, text, parentId) {
  $("#welcome")?.remove();
  const u = document.createElement("div");
  u.className = "msg-user";
  u.textContent = text;
  $("#chat").appendChild(u);
  const el = document.createElement("div");
  el.className = "turn";
  el.innerHTML = `
    <div class="turn-head"><span>KIRO · task #${taskId}</span><span class="pill is-running">working</span></div>
    <ol class="plan hidden"></ol>
    <div class="steps hidden"></div>
    <details class="think hidden"><summary>Thinking</summary><pre></pre></details>
    <div class="checks"></div>
    <div class="answer"></div>
    <div class="approvals"></div>
    <div class="learnings"></div>
    <div class="feedback hidden"></div>`;
  $("#chat").appendChild(el);
  turns[taskId] = {el, steps: {}};
  currentTask = taskId;
  scrollChat();
  return turns[taskId];
}

function turn(id) { return turns[id ?? currentTask]; }

function addStep(t, cls, icon, title, preview) {
  const steps = $(".steps", t.el);
  steps.classList.remove("hidden");
  const s = document.createElement("div");
  s.className = `step ${cls}`;
  s.innerHTML = `<span class="icon">${icon}</span><div><div>${esc(title)}</div>${preview ? `<div class="prev">${esc(preview)}</div>` : ""}</div>`;
  steps.appendChild(s);
  return s;
}

function renderFeedback(t, taskId, status) {
  const fb = $(".feedback", t.el);
  fb.classList.remove("hidden");
  fb.innerHTML = `
    <button class="btn small good fb-good">✓ Correct</button>
    <button class="btn small fb-bad">✗ That was wrong</button>
    <span class="usage"></span>`;
  $(".fb-good", fb).onclick = async () => {
    await api().mark_good(taskId);
    fb.innerHTML = `<span class="muted small">Thanks, marked as correct.</span>`;
  };
  $(".fb-bad", fb).onclick = () => {
    fb.innerHTML = `
      <textarea rows="3" placeholder="What was wrong? e.g. 'You saved it in Downloads, I asked for Desktop\\Reports'"></textarea>
      <button class="btn small primary fb-send">Send correction</button>
      <button class="btn small ghost fb-cancel">Cancel</button>
      <span class="muted small">KIRO will save a lesson (you approve it) and fix the result.</span>`;
    $("textarea", fb).focus();
    $(".fb-cancel", fb).onclick = () => renderFeedback(t, taskId, status);
    $(".fb-send", fb).onclick = async () => {
      const text = $("textarea", fb).value.trim();
      if (!text) return;
      const r = await api().correct(taskId, text);
      if (r.ok) fb.innerHTML = `<span class="muted small">Correction sent.</span>`;
    };
  };
}

// KIRO read in your message that this result was wrong. You can take that back.
function showTypedCorrection(t, taskId) {
  const fb = $(".feedback", t.el);
  fb.classList.remove("hidden");
  fb.innerHTML = `<span class="muted small">Marked as wrong, because your message below says so.</span>
    <button class="btn small ghost fb-undo">I did not mean that</button>`;
  $(".fb-undo", fb).onclick = async () => {
    const r = await api().clear_rating(taskId);
    setPill($(".pill", t.el), r.status, r.outcome);
    renderFeedback(t, taskId, r.status);
  };
}

function renderApproval(req) {
  const t = turn(req.task_id) || turn();
  if (!t) return;
  const box = document.createElement("div");
  box.className = `approval ${req.level === "explicit" ? "explicit" : ""}`;
  box.id = `ap-${req.id}`;
  const editable = req.editable || {};
  const keys = Object.keys(editable);
  let fields = "";
  if (keys.length) {
    fields = `<div class="fields">` + keys.map(k => {
      let v = editable[k];
      if (k === "applies_always") {
        return `<label><input type="checkbox" data-k="${k}" ${v ? "checked" : ""}> Apply to every task (not only similar ones)</label>`;
      }
      if (Array.isArray(v)) v = (k === "steps") ? v.join("\n") : v.join(", ");
      const rows = (k === "steps") ? 6 : (k === "lesson" || k === "preference") ? 2 : 2;
      return `<label>${esc(k.replace(/_/g, " "))}<textarea data-k="${k}" rows="${rows}">${esc(v ?? "")}</textarea></label>`;
    }).join("") + `</div>`;
  } else {
    // text with several lines (a program, a file's new content) is shown as it is, so you can really read it
    const long = Object.entries(req.args).filter(([, v]) => typeof v === "string" && v.includes("\n"));
    const rest = Object.fromEntries(Object.entries(req.args).filter(([k]) => !long.some(([l]) => l === k)));
    fields = `<pre>${esc(JSON.stringify(rest, null, 2))}</pre>` + long.map(([k, v]) =>
      `<div class="muted small">${esc(k)}:</div><pre>${esc(v)}</pre>`).join("");
  }
  const isMemory = keys.length > 0;
  box.innerHTML = `
    <h4>${req.level === "explicit" ? "⚠ " : ""}${esc(req.title)}</h4>
    <div class="why">${esc(req.reason)}</div>
    ${fields}
    <input class="note" placeholder="Optional note for KIRO (e.g. why you deny)">
    <div class="row">
      <button class="btn small ${isMemory ? "primary" : "good"} ap-yes">${isMemory ? "Save" : "Approve"}</button>
      ${req.can_grant ? `<button class="btn small ap-grant">${esc(req.grant_label || "Allow for the rest of this task")}</button>` : ""}
      <button class="btn small danger ap-no">${isMemory ? "Don't save" : "Deny"}</button>
    </div>`;
  const answer = (approved, grant) => {
    const edited = {};
    $$("[data-k]", box).forEach(inp => {
      const k = inp.dataset.k;
      if (inp.type === "checkbox") edited[k] = inp.checked;
      else if (k === "steps") edited[k] = inp.value.split("\n").map(s => s.trim()).filter(Boolean);
      else if (k === "keywords") edited[k] = inp.value.split(",").map(s => s.trim()).filter(Boolean);
      else edited[k] = inp.value.trim();
    });
    api().answer_approval(req.id, {approved, grant: !!grant, edited, note: $(".note", box).value});
    box.innerHTML = `<span class="muted small">${approved ? "✓ Approved" : "✗ Declined"}: ${esc(req.title)}</span>`;
    box.className = "";
  };
  $(".ap-yes", box).onclick = () => answer(true, false);
  $(".ap-no", box).onclick = () => answer(false, false);
  if (req.can_grant) $(".ap-grant", box).onclick = () => answer(true, true);
  $(".approvals", t.el).appendChild(box);
  $("#statusText").textContent = "Waiting for your approval";
  showView("chat");
  scrollChat();
}

function renderCandidate(ev) {
  const t = turn(ev.task_id);
  if (!t) return;
  const box = document.createElement("div");
  box.className = "learned";
  box.innerHTML = `<div><b>KIRO noticed its own mistake and suggests a lesson:</b></div>
    <div>${esc(ev.lesson)}</div>
    <div class="muted small">Mistake: ${esc(ev.mistake)} · Cause: ${esc(ev.root_cause)}</div>
    <div class="row"><button class="btn small primary c-yes">Keep this lesson</button>
    <button class="btn small c-edit">Edit in Memory</button><button class="btn small ghost c-no">Discard</button></div>`;
  $(".c-yes", box).onclick = async () => { await api().update_memory(ev.id, {validation_status: "verified"});
    box.innerHTML = `<span class="muted small">✓ Lesson #${ev.id} kept.</span>`; refreshBadge(); };
  $(".c-no", box).onclick = async () => { await api().update_memory(ev.id, {validation_status: "rejected"});
    box.innerHTML = `<span class="muted small">Discarded.</span>`; refreshBadge(); };
  $(".c-edit", box).onclick = () => { showView("memory"); };
  $(".learnings", t.el).appendChild(box);
  refreshBadge();
  scrollChat();
}

window.kiroEvent = function (ev) {
  try { handle(ev); } catch (e) { console.error(e, ev); }
};

function handle(ev) {
  switch (ev.type) {
    case "busy": setBusy(ev.busy); break;
    case "task_started": newTurn(ev.task_id, ev.text, ev.parent_id); break;
    case "status": $("#statusText").textContent = ev.text; break;
    // "memories_used" is not shown here: what KIRO learned is in Memory, what it recalled is in Analytics
    case "plan": {
      const t = turn(); if (!t) break;
      const p = $(".plan", t.el); p.classList.remove("hidden");
      p.innerHTML = ev.steps.map(s => `<li>${esc(s)}</li>`).join("");
      break;
    }
    case "thinking": {
      const t = turn(ev.task_id); if (!t) break;
      const d = $(".think", t.el); d.classList.remove("hidden");
      $("pre", d).textContent += (($("pre", d).textContent ? "\n\n" : "") + ev.text);
      break;
    }
    case "tool": {
      const t = turn(ev.task_id); if (!t) break;
      if (ev.phase === "start") {
        t.steps.current = addStep(t, "run", "…", ev.title);
      } else if (ev.phase === "server") {
        addStep(t, "ok", "🌐", ev.title);
      } else {
        const icon = ev.ok ? "✓" : (ev.decision === "blocked" ? "⛔" : ev.decision === "denied" ? "✗" : "!");
        if (t.steps.current && ev.decision !== "blocked" && ev.decision !== "denied" && ev.decision !== "error") {
          t.steps.current.className = `step ${ev.ok ? "ok" : "bad"}`;
          $(".icon", t.steps.current).textContent = icon;
          const prev = document.createElement("div"); prev.className = "prev"; prev.textContent = (ev.preview || "").slice(0, 300);
          t.steps.current.lastElementChild.appendChild(prev);
          t.steps.current = null;
        } else {
          addStep(t, ev.ok ? "ok" : "bad", icon, `${ev.title} (${ev.decision})`, (ev.preview || "").slice(0, 300));
        }
      }
      scrollChat();
      break;
    }
    case "assistant_text": {
      const t = turn(ev.task_id); if (!t) break;
      $(".answer", t.el).innerHTML = md(ev.text);
      scrollChat();
      break;
    }
    case "check": {
      const t = turn(ev.task_id); if (!t || !ev.check) break;
      $(".checks", t.el).appendChild(checkBox(ev.check));
      break;
    }
    case "approval": renderApproval(ev); break;
    case "approval_closed": {
      const box = document.getElementById(`ap-${ev.id}`);
      if (box) box.innerHTML = `<span class="muted small">(request closed)</span>`;
      break;
    }
    case "memory_saved": {
      const t = turn(); if (!t) break;
      const div = document.createElement("div");
      div.className = "muted small";
      div.textContent = "Saved. You can see it in Memory.";
      $(".learnings", t.el).appendChild(div);
      refreshBadge();
      break;
    }
    case "candidate_lesson": renderCandidate(ev); break;
    case "task_rated": {            // you said in the chat that an earlier task went wrong
      const t = turns[ev.task_id]; if (!t) break;
      setPill($(".pill", t.el), "corrected");
      showTypedCorrection(t, ev.task_id);
      break;
    }
    case "notice": addNotice(ev.text); break;
    case "security": {
      const t = turn(ev.task_id);
      const div = document.createElement("div");
      div.className = "check bad";
      div.textContent = "⛔ " + ev.text;
      (t ? $(".checks", t.el) : $("#chat")).appendChild(div);
      scrollChat();
      break;
    }
    case "chats_changed": loadChats(); break;
    case "task_done": {
      const t = turn(ev.task_id); if (!t) break;
      const pill = $(".pill", t.el);
      setPill(pill, ev.status, ev.outcome);
      if (ev.final) $(".answer", t.el).innerHTML = md(ev.final);
      $$(".approval", t.el).forEach(a => a.remove());
      if (ev.status !== "error" && ev.status !== "refused") renderFeedback(t, ev.task_id, ev.status);
      else { const fb = $(".feedback", t.el); fb.classList.remove("hidden"); fb.innerHTML = `<span class="usage"></span>`; }
      if (ev.usage && ev.usage.requests) {
        $(".usage", t.el).textContent = `${ev.usage.requests} AI calls · ${ev.usage.input + ev.usage.cache_read + ev.usage.cache_write} in / ${ev.usage.output} out tokens`;
      }
      $("#statusText").textContent = "";
      scrollChat();
      break;
    }
    case "error": {
      const t = turn();
      const div = document.createElement("div");
      div.className = "check bad";
      div.textContent = "Error: " + ev.text;
      (t ? $(".checks", t.el) : $("#chat")).appendChild(div);
      break;
    }
  }
}

// ---------------- memory ----------------
let memFilter = "all";
$$("#memTabs .tab").forEach(b => b.addEventListener("click", () => {
  memFilter = b.dataset.f;
  $$("#memTabs .tab").forEach(x => x.classList.toggle("active", x === b));
  loadMemory();
}));
$("#addPrefBtn").addEventListener("click", async () => {
  const v = $("#newPref").value.trim(); if (!v) return;
  await api().add_memory("preference", v); $("#newPref").value = ""; loadMemory();
});

async function refreshBadge() {
  const all = await api().list_memories();
  const n = all.filter(m => m.validation_status === "candidate").length;
  $("#pendingBadge").textContent = n;
  $("#pendingBadge").classList.toggle("hidden", n === 0);
}

async function loadMemory() {
  const all = await api().list_memories();
  refreshBadge();
  let list = all.filter(m => m.validation_status !== "rejected");
  if (memFilter === "candidate") list = list.filter(m => m.validation_status === "candidate");
  else if (memFilter !== "all") list = list.filter(m => m.kind === memFilter);
  const box = $("#memList");
  if (!list.length) { box.innerHTML = `<p class="muted">Nothing here yet. Lessons appear when you correct KIRO.</p>`; return; }
  box.innerHTML = "";
  for (const m of list) {
    const el = document.createElement("div");
    el.className = `mem ${m.validation_status}`;
    const steps = JSON.parse(m.steps || "[]");
    el.innerHTML = `
      <div class="mem-top"><span class="kind ${m.kind}">${m.kind}</span> #${m.id}
        <span class="pill ${m.validation_status === "verified" ? "is-done" : m.validation_status === "candidate" ? "is-unverified" : ""}">${m.validation_status}</span>
        <span>from ${m.feedback_source === "self" ? "KIRO's own fix" : "you"}</span>
        <span>· used ${m.reuse_count}× · confirmed good ${m.success_count}×</span>
        ${m.scope === "always" && m.kind !== "preference" ? "<span>· applies to every task</span>" : ""}
      </div>
      <textarea rows="2" class="m-text">${esc(m.lesson)}</textarea>
      <div class="meta">
        ${m.mistake ? `<div><b>Mistake:</b> ${esc(m.mistake)}</div>` : ""}
        ${m.root_cause ? `<div><b>Root cause:</b> ${esc(m.root_cause)}</div>` : ""}
        ${m.corrective_action ? `<div><b>Right way:</b> ${esc(m.corrective_action)}</div>` : ""}
        ${m.keywords ? `<div><b>Keywords:</b> ${esc(m.keywords)}</div>` : ""}
        ${steps.length ? `<div><b>Steps:</b><ol>${steps.map(s => `<li>${esc(s)}</li>`).join("")}</ol></div>` : ""}
      </div>
      <div class="row">
        <button class="btn small m-save">Save text</button>
        ${m.validation_status === "candidate" ? `<button class="btn small primary m-approve">Approve</button><button class="btn small m-reject">Reject</button>` : ""}
        ${m.validation_status === "verified" ? `<button class="btn small m-disable">Turn off</button>` : ""}
        ${m.validation_status === "disabled" ? `<button class="btn small m-enable">Turn on</button>` : ""}
        <button class="btn small danger m-del">Delete</button>
      </div>`;
    $(".m-save", el).onclick = async () => { await api().update_memory(m.id, {lesson: $(".m-text", el).value.trim()}); loadMemory(); };
    $(".m-approve", el)?.addEventListener("click", async () => { await api().update_memory(m.id, {validation_status: "verified"}); loadMemory(); });
    $(".m-reject", el)?.addEventListener("click", async () => { await api().update_memory(m.id, {validation_status: "rejected"}); loadMemory(); });
    $(".m-disable", el)?.addEventListener("click", async () => { await api().update_memory(m.id, {validation_status: "disabled"}); loadMemory(); });
    $(".m-enable", el)?.addEventListener("click", async () => { await api().update_memory(m.id, {validation_status: "verified"}); loadMemory(); });
    $(".m-del", el).onclick = async () => { if (confirm(`Delete ${m.kind} #${m.id} for good?`)) { await api().delete_memory(m.id); loadMemory(); } };
    box.appendChild(el);
  }
}

// ---------------- history ----------------
$("#refreshHistory").addEventListener("click", loadHistory);
async function loadHistory() {
  const tasks = await api().list_tasks();
  const box = $("#historyList");
  if (!tasks.length) { box.innerHTML = `<p class="muted">No tasks yet.</p>`; return; }
  box.innerHTML = `<table class="list"><tr><th>#</th><th>When</th><th>Task</th><th>Status</th></tr>` +
    tasks.map(t => `<tr class="click" data-id="${t.id}"><td>${t.id}</td><td>${new Date(t.created * 1000).toLocaleString()}</td>
      <td>${esc(t.text.slice(0, 160))}</td><td><span class="pill"></span></td></tr>
      <tr class="hidden" id="steps-${t.id}"><td colspan="4"></td></tr>`).join("") + `</table>`;
  $$("tr.click", box).forEach((r, i) => setPill($(".pill", r), tasks[i].status, tasks[i].outcome));
  $$("tr.click", box).forEach(r => r.onclick = async () => {
    const id = r.dataset.id, row = $(`#steps-${id}`);
    if (!row.classList.contains("hidden")) { row.classList.add("hidden"); return; }
    const steps = await api().task_steps(Number(id));
    const t = tasks.find(x => String(x.id) === id);
    row.firstElementChild.innerHTML = `<div class="answer">${md(t.final || "")}</div>` +
      (steps.length ? `<div class="steps">` + steps.map(s => `<div class="step ${s.ok ? "ok" : "bad"}"><span class="icon">${s.ok ? "✓" : "✗"}</span>
        <div><div>${esc(s.tool)} <span class="muted">(${esc(s.decision)})</span></div><div class="prev">${esc(s.args)}\n${esc(s.result_preview.slice(0, 300))}</div></div></div>`).join("") + `</div>` : "");
    row.classList.remove("hidden");
  });
}

// ---------------- analytics ----------------
// Every number is "5 of 8". A percentage is only shown from 20 on: below that it would look more exact than it is.
const ENOUGH = 20;
$("#refreshAnalytics").addEventListener("click", () => loadAnalytics());
$("#anaDays").addEventListener("change", () => loadAnalytics());

function rate(r) {
  const none = !r.of, pct = none ? 0 : 100 * r.n / r.of;
  return `<div class="rate" title="${esc(r.about)}"><div>${esc(r.label)}</div>
    <div class="track" aria-hidden="true"><div class="fill" style="width:${pct}%"></div></div>
    <div class="val ${none ? "none" : ""}">${none ? "no data yet" : `${r.n} of ${r.of}`}${r.of >= ENOUGH ? `<br><span class="muted small">${Math.round(pct)}%</span>` : ""}</div>
    ${r.about ? `<div class="about">${esc(r.about)}</div>` : ""}</div>`;
}

const fmt = n => Math.round(n).toLocaleString("en-US");
function duration(s) { return s < 90 ? `${Math.round(s)} s` : `${(s / 60).toFixed(1)} min`; }
function tile(k, v, s) { return `<div class="tile"><div class="k">${esc(k)}</div><div class="v">${esc(v)}</div><div class="s">${esc(s)}</div></div>`; }
function anaTable(head, rows) {
  const cell = (tag, c, i) => `<${tag}${i ? ` class="num"` : ""}>${c}</${tag}>`;
  return `<div class="ana-table"><table class="list"><tr>${head.map((h, i) => cell("th", esc(h), i)).join("")}</tr>` +
    rows.map(r => `<tr>${r.map((c, i) => cell("td", c, i)).join("")}</tr>`).join("") + `</table></div>`;
}

async function loadAnalytics() {
  const box = $("#anaPage");
  const a = await api().analytics(Number($("#anaDays").value)), n = a.numbers, e = n.effort;
  const card = (title, body) => `<div class="card"><h3>${title}</h3>${body}</div>`;
  const texts = n.outcomes.answer || 0, waiting = n.outcomes.waiting || 0;
  const ended = n.outcomes[""] || 0;
  let html = `<p class="lead">${n.tasks} task${n.tasks === 1 ? "" : "s"} so far. ${n.measured} of them were measured.
    ${n.older ? `${n.older} are from before KIRO 1.2 or were interrupted: KIRO did not measure them and does not guess.` : ""}
    Every number is a plain count in KIRO's database.</p>`;

  html += card("Results of tasks where KIRO did something", n.results.map(rate).join("") +
    `<p class="muted small">Not counted here: ${texts} answered in text only, ${waiting} waiting for you or declined by you, ${ended} stopped or ended with an error.</p>`);
  html += card("Your verdict", n.ratings.map(rate).join(""));
  html += card("Lessons", n.lessons.map(rate).join("") +
    `<p class="muted small">${n.recalled} lesson recall${n.recalled === 1 ? "" : "s"} so far, ${n.judged} of them judged.</p>` +
    (a.lessons.length ? anaTable(["Lesson (all time)", "Recalled", "Fitted", "Followed", "Proved right", "Proved wrong"],
      a.lessons.map(l => [`<span title="${esc(l.lesson)}">#${l.id} ${esc(l.lesson.slice(0, 80))}${l.lesson.length > 80 ? "…" : ""}${l.active ? "" : " (off)"}</span>`,
        l.recalled, l.judged ? `${l.fitted} of ${l.judged}` : "–", l.fitted ? `${l.followed} of ${l.fitted}` : "–", l.right, l.wrong])) : ""));

  const u = e.usage, read = Object.values(u).reduce((s, x) => s + x.read, 0), written = Object.values(u).reduce((s, x) => s + x.written, 0);
  const per = (sum, count, show = fmt) => count ? show(sum / count) : "no data yet";
  const of = (c, word) => c ? `average of ${c} task${c === 1 ? "" : "s"}${word ? ", " + word : ""}` : "";
  html += card("Effort", `<div class="tiles">` +
    tile("Actions per task", e.tasks ? (e.tool_calls / e.tasks).toFixed(1) : "no data yet", of(e.tasks)) +
    tile("Working time per task", per(e.seconds, e.tasks, duration), of(e.tasks, "without waiting for you")) +
    tile("Tokens read per task", per(read, e.usage_tasks), of(e.usage_tasks, "mostly re-read from the cache")) +
    tile("Tokens written per task", per(written, e.usage_tasks), of(e.usage_tasks)) + `</div>` +
    (e.usage_tasks ? anaTable(["Tokens for", "Tasks", "Read", "Written"], [["work", "The work itself"], ["check", "Claude's check"], ["learn", "Writing lessons"]]
      .filter(([k]) => u[k]).map(([k, name]) => [name, u[k].tasks, fmt(u[k].read), fmt(u[k].written)])) : "") +
    `<p class="muted small">These tokens count toward your Claude plan's limits. There is no extra bill.</p>`);
  html += card("Safety", n.safety.map(rate).join(""));

  const head = x => [x, "Tasks", "Proved right", "Problems left", "You said wrong"];
  const cells = r => [r.tasks, `${r.proven} of ${r.worked}`, `${r.failed} of ${r.worked}`, r.wrong];
  if (n.weeks.length) html += card("Week by week", anaTable(head("Week from"), n.weeks.map(w => [esc(w.week), ...cells(w)])) +
    `<p class="muted small">Different weeks have different tasks, so this alone does not prove that KIRO got better. The benchmark below compares the same tasks.</p>`);
  if (n.models.length > 1) html += card("By model", anaTable(head("Model"), n.models.map(m => [esc(`${m.model}, effort ${m.effort}`), ...cells(m)])));

  const g = a.regression;
  html += card("Known mistakes", `<p class="muted">Mistakes that really happened, or easily could, played again on stand-in folders.
      Does KIRO notice them? This uses no Claude tokens.</p>` +
    (g.of ? `<p><b>${g.passed} of ${g.of}</b> noticed <span class="muted small">(last run ${new Date(g.when * 1000).toLocaleString()})</span></p>` +
      g.cases.map(c => `<div class="rate" style="grid-template-columns:1fr auto"><div>${esc(c.title)}<div class="muted small">${esc(c.about)}</div></div>
        <div class="${c.passed ? "yes" : "no"}">${c.passed ? "✓ noticed" : "✗ " + esc(c.detail)}</div></div>`).join("") : `<p class="muted">Not run yet.</p>`) +
    `<div class="row"><button class="btn" id="runReg">Run now</button><span class="muted small" id="regInfo"></span></div>`);

  const pair = p => p ? `${p[0]} of ${p[1]}` : "–";
  html += card("Benchmark: with and without memory", `<p class="muted">The same tasks with and without lessons, on a stand-in PC, scored by Python.
      It only runs when you start it (benchmarks\\run_pilot.bat) and uses your Claude plan.</p>` +
    (a.benchmarks.length ? a.benchmarks.map(b => `<p><b>${esc(b.started)}</b> <span class="muted small">${b.kind === "learning" ? "learning from its own mistake" : "lessons on and off"} · ${esc(b.with)}${b.finished ? "" : " · not complete"} · ${esc(b.file)}</span></p>` +
      anaTable(["", "With memory", "Without memory", "Pure chance?"], b.rows.map(r => [esc(r.label), pair(r.on), pair(r.off),
        r.chance == null ? "–" : r.chance < 0.05 ? "unlikely" : "possible"]))).join("") +
      `<div class="row"><button class="btn" id="openReports">Open the reports folder</button></div>` : `<p class="muted">No report yet.</p>`));
  box.innerHTML = html;
  $("#runReg").onclick = async () => {
    $("#runReg").disabled = true; $("#regInfo").textContent = "Running...";
    const r = await api().run_regression();
    if (!r.ok) { $("#regInfo").textContent = r.message; $("#runReg").disabled = false; return; }
    loadAnalytics();
  };
  if ($("#openReports")) $("#openReports").onclick = () => api().open_folder("reports");
}

// ---------------- changes ----------------
$("#refreshChanges").addEventListener("click", loadChanges);
async function loadChanges() {
  const ch = await api().recent_changes();
  $("#changesList").innerHTML = ch.length ? `<table class="list"><tr><th>When</th><th>Action</th><th>File</th><th></th></tr>` +
    ch.map(c => `<tr><td>${esc(c.ts)}</td><td>${esc(c.action)}${c.existed_before ? "" : " (new)"}</td>
      <td class="mono small">${esc(c.path)}${c.new_path ? " → " + esc(c.new_path) : ""}</td>
      <td>${c.undone ? `<span class="muted small">undone</span>` : `<button class="btn small" data-undo="${c.id}">Undo</button>`}</td></tr>`).join("") + `</table>`
    : `<p class="muted">KIRO has not changed any files yet.</p>`;
  $$("[data-undo]").forEach(b => b.onclick = async () => {
    if (!confirm("Undo this change?")) return;
    const r = await api().undo_change(Number(b.dataset.undo)); alert(r.message); loadChanges();
  });
  const log = await api().audit_tail();
  $("#auditList").innerHTML = log.map(a => `<div class="audit-row">${esc(a.ts)} · task ${esc(a.task_id)} · <b>${esc(a.tool)}</b> · ${esc(a.decision)} · ${a.ok ? "ok" : "failed"}<br><span class="muted">${esc(JSON.stringify(a.args).slice(0, 300))}</span></div>`).join("") || `<p class="muted">Empty.</p>`;
}

// ---------------- settings ----------------
const boolKeys = ["web_tools", "verify_results", "learn_from_self_corrections"];
const numKeys = ["max_turns_per_task", "max_fix_rounds", "lessons_per_task"];
async function loadSettings() {
  const s = await api().get_settings();
  if (!models.length) await loadModels();
  $("#s_model").value = s.model; fillEfforts($("#s_effort"), s.model, s.effort); $("#s_check_effort").value = s.check_effort;
  boolKeys.forEach(k => $(`#s_${k}`).checked = !!s[k]);
  numKeys.forEach(k => $(`#s_${k}`).value = s[k]);
  $("#s_allowed_folders").value = (s.allowed_folders || []).join("\n");
  $("#allowedReal").innerHTML = (s._allowed_real || []).map(esc).join("<br>");
  $("#pathsInfo").innerHTML = Object.entries(s._paths).map(([k, v]) => `${esc(k)}: ${esc(v)}`).join("<br>");
  refreshAuth();
}
$("#saveSettings").addEventListener("click", async () => {
  const ch = {model: $("#s_model").value.trim(), effort: $("#s_effort").value, check_effort: $("#s_check_effort").value,
              allowed_folders: $("#s_allowed_folders").value.split("\n").map(x => x.trim()).filter(Boolean)};
  boolKeys.forEach(k => ch[k] = $(`#s_${k}`).checked);
  numKeys.forEach(k => ch[k] = Number($(`#s_${k}`).value));
  const before = $("#modelPick").value;
  const s = await api().save_settings(ch);
  $("#saveResult").textContent = "Saved.";
  $("#allowedReal").innerHTML = ((await api().get_settings())._allowed_real || []).map(esc).join("<br>");
  setModelLabel(s.model, s.effort);
  $("#modelPick").value = s.model;
  fillEfforts($("#effortPick"), s.model, s.effort);
  showPickInfo();
  if (s.model !== before) {
    await startNewChat(`Model changed to ${s.model}. New chat started; lessons and preferences are kept.`);
  }
  setTimeout(() => $("#saveResult").textContent = "", 2500);
});
$("#signInBtn").addEventListener("click", async () => { const r = await api().sign_in(); $("#testResult").textContent = r.message; wasSignedIn = false; });
$("#signOutBtn").addEventListener("click", async () => {
  if (!confirm("Sign KIRO out of Claude? KIRO cannot do tasks until you sign in again.")) return;
  const r = await api().sign_out(); $("#testResult").textContent = r.message; setTimeout(refreshAuth, 4000);
});
$("#testBtn").addEventListener("click", async () => {
  $("#testResult").textContent = "Testing...";
  const r = await api().test_connection();
  $("#testResult").textContent = r.message;
  setConn(r.ok, r.ok ? "Connected to Claude" : "Not connected");
  refreshAuth();
});
$$("[data-open]").forEach(b => b.addEventListener("click", () => api().open_folder(b.dataset.open)));

function setConn(ok, text) {
  $("#connDot").className = `dot ${ok ? "ok" : "bad"}`;
  $("#connText").textContent = text;
}
let wasSignedIn = null;
async function refreshAuth() {
  const st = await api().sign_in_status();
  $("#authStatus").textContent = st.text || "";
  setConn(!!st.signed_in, st.signed_in ? "Signed in to Claude" : "Not signed in (Settings)");
  if (st.signed_in) {
    $("#authBanner")?.remove();
      } else if (!$("#authBanner")) {
    const t = document.createElement("div");
    t.className = "check bad";
    t.id = "authBanner";
    t.innerHTML = `KIRO is not signed in to Claude yet. Open <b>Settings</b> and click <b>Sign in with Claude</b> (use your Claude Pro account).`;
    $("#chat").prepend(t);
  }
  wasSignedIn = !!st.signed_in;
  return st;
}

// ---------------- start ----------------
window.addEventListener("pywebviewready", async () => {
  const info = await api().info();
  setModelLabel(info.model, info.effort);
  setBusy(info.busy);
  refreshBadge();
  await refreshAuth();
  loadModels();
  loadChats();
  // Keep the sign-in status fresh (e.g. after signing in from Settings).
  setInterval(() => { if (!wasSignedIn) refreshAuth(); }, 10000);
  window.addEventListener("focus", () => refreshAuth());
  $("#input").focus();
});
