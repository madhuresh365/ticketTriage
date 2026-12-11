// ---------- helpers ----------
const $ = (id) => document.getElementById(id);
const state = { tickets: [], charts: {} };

async function api(url, options = {}) {
  const res = await fetch(url, options);
  let data = {};
  try { data = await res.json(); } catch (e) { /* non-JSON response */ }
  if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`);
  return data;
}

function escapeHtml(text) {
  const div = document.createElement("div");
  div.textContent = text ?? "";
  return div.innerHTML;
}

function toast(message, type = "") {
  const el = $("toast");
  el.textContent = message;
  el.className = `toast show ${type}`;
  clearTimeout(el._timer);
  el._timer = setTimeout(() => (el.className = "toast"), 3000);
}

function setLoading(btn, loading, text = "Working…") {
  if (loading) {
    btn.dataset.label = btn.innerHTML;
    btn.innerHTML = `<span class="spinner"></span>${text}`;
    btn.disabled = true;
  } else {
    btn.innerHTML = btn.dataset.label;
    btn.disabled = false;
  }
}

const priorityClass = (p) => p.slice(0, 2).toLowerCase(); // "P1 - Critical" -> "p1"
const priorityBadge = (p) => `<span class="badge ${priorityClass(p)}">${p}</span>`;
const categoryBadge = (c) => `<span class="badge cat">${c}</span>`;

// ---------- single ticket ----------
async function triageTicket() {
  const complaint = $("complaint").value.trim();
  if (complaint.length < 10) return toast("Enter at least 10 characters to triage.", "error");

  const btn = $("triageBtn");
  setLoading(btn, true, "Analyzing…");
  try {
    const data = await api("/api/triage", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ complaint }),
    });
    renderResult(data.ticket);
    $("complaint").value = "";
    updateCount();
    toast(`${data.ticket.ticket_id} triaged`, "success");
    refreshAll();
  } catch (err) {
    toast(err.message, "error");
  } finally {
    setLoading(btn, false);
  }
}

function renderResult(t) {
  $("resultBody").className = "result";
  $("resultBody").innerHTML = `
    <div class="result-head">
      <span class="ticket-id">${t.ticket_id}</span>
      <span class="engine-tag">${t.engine === "AI" ? "Classified by AI" : "Classified by rules"}</span>
    </div>
    <p class="result-complaint">“${escapeHtml(t.complaint)}”</p>
    <div class="result-grid">
      <div class="result-field"><span>Category</span>${categoryBadge(t.category)}</div>
      <div class="result-field"><span>Priority</span>${priorityBadge(t.priority)}</div>
      <div class="result-field"><span>Sentiment</span><strong class="sent-${t.sentiment}">${t.sentiment}</strong></div>
      <div class="result-field"><span>Assigned team</span><strong>${t.assigned_team}</strong></div>
    </div>
    <div class="reply-box">
      <div class="reply-head">Drafted reply
        <button class="btn btn-ghost btn-sm" id="copyBtn">Copy reply</button>
      </div>
      <div class="reply-text" id="replyText">${escapeHtml(t.drafted_reply)}</div>
    </div>`;
  $("copyBtn").addEventListener("click", copyReply);
}

function renderBulk(tickets, label) {
  $("resultBody").className = "result";
  $("resultBody").innerHTML = `
    <div class="result-head">
      <span class="ticket-id">${tickets.length} tickets processed</span>
      <span class="engine-tag">${label}</span>
    </div>
    <p class="muted" style="margin-bottom:10px">Select a ticket to see its full result and reply.</p>
    <ul class="bulk-list">
      ${tickets.map((t) => `
        <li data-id="${t.id}">
          ${priorityBadge(t.priority)}
          <span class="truncate">${escapeHtml(t.complaint)}</span>
          ${categoryBadge(t.category)}
        </li>`).join("")}
    </ul>`;
  document.querySelectorAll(".bulk-list li").forEach((li) =>
    li.addEventListener("click", () => {
      const t = tickets.find((x) => x.id === Number(li.dataset.id));
      if (t) renderResult(t);
    })
  );
}

async function copyReply() {
  const text = $("replyText").innerText;
  try {
    await navigator.clipboard.writeText(text);
  } catch (e) {
    // Fallback for browsers that block the clipboard API
    const temp = document.createElement("textarea");
    temp.value = text;
    document.body.appendChild(temp);
    temp.select();
    document.execCommand("copy");
    temp.remove();
  }
  toast("Reply copied to clipboard", "success");
}

// ---------- bulk: samples & CSV ----------
async function loadSamples() {
  const btn = $("sampleBtn");
  setLoading(btn, true, "Processing…");
  try {
    const data = await api("/api/samples", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ use_ai: $("bulkAi").checked }),
    });
    renderBulk(data.tickets, "Sample tickets");
    toast(`Loaded ${data.count} sample tickets`, "success");
    refreshAll();
  } catch (err) {
    toast(err.message, "error");
  } finally {
    setLoading(btn, false);
  }
}

async function uploadCSV(file) {
  if (!file) return;
  if (!file.name.toLowerCase().endsWith(".csv")) return toast("Only .csv files are supported.", "error");

  const form = new FormData();
  form.append("file", file);
  form.append("use_ai", $("bulkAi").checked ? "true" : "false");

  const zone = $("dropzone");
  const original = zone.innerHTML;
  zone.innerHTML = `<strong>Processing ${escapeHtml(file.name)}…</strong><span class="muted">This can take a moment.</span>`;
  try {
    const data = await api("/api/upload", { method: "POST", body: form });
    renderBulk(data.tickets, `From ${file.name}`);
    toast(`Processed ${data.count} tickets from CSV`, "success");
    refreshAll();
  } catch (err) {
    toast(err.message, "error");
  } finally {
    zone.innerHTML = original;
    bindFileInput(); // the input was re-created, so re-attach its listener
  }
}

function bindFileInput() {
  const input = $("csvInput");
  input.value = "";
  input.addEventListener("change", () => uploadCSV(input.files[0]));
}

// ---------- history ----------
async function loadTickets() {
  const data = await api("/api/tickets");
  state.tickets = data.tickets;
  renderTable();
}

function renderTable() {
  const search = $("searchInput").value.toLowerCase();
  const category = $("categoryFilter").value;
  const rows = state.tickets.filter(
    (t) => (!category || t.category === category) && t.complaint.toLowerCase().includes(search)
  );

  $("tableEmpty").style.display = rows.length ? "none" : "block";
  $("ticketTable").innerHTML = rows.map((t) => `
    <tr>
      <td><strong>${t.ticket_id}</strong></td>
      <td class="complaint-cell"><span class="truncate" title="${escapeHtml(t.complaint)}">${escapeHtml(t.complaint)}</span></td>
      <td>${categoryBadge(t.category)}</td>
      <td>${priorityBadge(t.priority)}</td>
      <td class="sent-${t.sentiment}">${t.sentiment}</td>
      <td>${t.assigned_team}</td>
      <td class="status-${t.status}">${t.status}</td>
      <td class="actions">
        <button class="btn btn-ghost btn-sm" onclick="viewTicket(${t.id})">View</button>
        <button class="btn btn-ghost btn-sm" onclick="toggleResolve(${t.id})">${t.status === "Resolved" ? "Reopen" : "Resolve"}</button>
      </td>
    </tr>`).join("");
}

function viewTicket(id) {
  const t = state.tickets.find((x) => x.id === id);
  if (!t) return;
  renderResult(t);
  $("resultPanel").scrollIntoView({ behavior: "smooth", block: "center" });
}

async function toggleResolve(id) {
  try {
    const data = await api(`/api/tickets/${id}/resolve`, { method: "POST" });
    toast(`Ticket marked ${data.status}`, "success");
    refreshAll();
  } catch (err) {
    toast(err.message, "error");
  }
}

async function clearAll() {
  if (!confirm("Delete all tickets? This cannot be undone.")) return;
  try {
    await api("/api/tickets", { method: "DELETE" });
    $("resultBody").className = "empty";
    $("resultBody").innerHTML = "<p>Triage a ticket to see its category, priority, sentiment, team and drafted reply here.</p>";
    toast("All tickets deleted", "success");
    refreshAll();
  } catch (err) {
    toast(err.message, "error");
  }
}

// ---------- dashboard ----------
async function loadStats() {
  const s = await api("/api/stats");
  $("statTotal").textContent = s.total;
  $("statUrgent").textContent = s.urgent;
  $("statResolved").textContent = s.resolved;
  $("statProcessed").textContent = `${s.total} processed`;
  $("statFrustrated").textContent = s.frustrated;

  const badge = $("engineBadge");
  badge.textContent = s.ai_enabled ? "AI engine on" : "Rule-based engine (no API key)";
  badge.classList.toggle("ai", s.ai_enabled);

  updateCharts(s);
}

function updateCharts(s) {
  if (typeof Chart === "undefined") return; // Chart.js failed to load (offline)

  const catLabels = Object.keys(s.by_category);
  const catData = Object.values(s.by_category);
  const priLabels = Object.keys(s.by_priority);
  const priData = Object.values(s.by_priority);

  if (!state.charts.category) {
    state.charts.category = new Chart($("categoryChart"), {
      type: "doughnut",
      data: { labels: catLabels, datasets: [{ data: catData, backgroundColor: ["#0e8c7f", "#c8372d", "#3b6fb6", "#d98a1c"], borderWidth: 2 }] },
      options: { maintainAspectRatio: false, cutout: "62%", plugins: { legend: { position: "right" } } },
    });
    state.charts.priority = new Chart($("priorityChart"), {
      type: "bar",
      data: { labels: priLabels, datasets: [{ label: "Tickets", data: priData, backgroundColor: ["#c8372d", "#d98a1c", "#3b6fb6", "#7a8a94"], borderRadius: 8 }] },
      options: { maintainAspectRatio: false, plugins: { legend: { display: false } }, scales: { y: { beginAtZero: true, ticks: { precision: 0 } } } },
    });
  } else {
    state.charts.category.data.datasets[0].data = catData;
    state.charts.priority.data.datasets[0].data = priData;
    state.charts.category.update();
    state.charts.priority.update();
  }
}

function refreshAll() {
  Promise.all([loadStats(), loadTickets()]).catch((err) => toast(err.message, "error"));
}

function updateCount() {
  $("charCount").textContent = `${$("complaint").value.length} / 2000`;
}

// ---------- init ----------
document.addEventListener("DOMContentLoaded", () => {
  $("triageBtn").addEventListener("click", triageTicket);
  $("sampleBtn").addEventListener("click", loadSamples);
  $("clearBtn").addEventListener("click", clearAll);
  $("complaint").addEventListener("input", updateCount);
  $("complaint").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) triageTicket();
  });
  $("searchInput").addEventListener("input", renderTable);
  $("categoryFilter").addEventListener("change", renderTable);
  bindFileInput();

  const zone = $("dropzone");
  zone.addEventListener("dragover", (e) => { e.preventDefault(); zone.classList.add("drag"); });
  zone.addEventListener("dragleave", () => zone.classList.remove("drag"));
  zone.addEventListener("drop", (e) => {
    e.preventDefault();
    zone.classList.remove("drag");
    uploadCSV(e.dataTransfer.files[0]);
  });

  refreshAll();
});
