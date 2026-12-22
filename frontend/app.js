const $ = s => document.querySelector(s);
/* Escape user-supplied text before inserting into HTML (XSS guard). */
const esc = v => String(v ?? "").replace(/[&<>"']/g,
  c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
/* Escape user-supplied text before inserting into HTML (XSS guard). */
const esc = v => String(v ?? "").replace(/[&<>"']/g,
  c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const token = () => localStorage.getItem("bmp_token") || "";
async function api(path, opts = {}) {
  const res = await fetch(path, {
    ...opts,
    headers: {"Content-Type": "application/json",
              "Authorization": "Bearer " + token(), ...(opts.headers || {})},
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(JSON.stringify(data.detail || data));
  return data;
}
document.querySelectorAll(".tab").forEach(b => b.onclick = () => {
  document.querySelectorAll(".tab,.panel").forEach(e => e.classList.remove("active"));
  b.classList.add("active");
  $("#tab-" + b.dataset.tab).classList.add("active");
});
function showWho() {
  const u = localStorage.getItem("bmp_user");
  $("#whoami").textContent = u ? "Logged in: " + u : "Not logged in";
}
showWho();

/* Customer lead form with client-side validation (server re-validates). */
$("#lead-form").onsubmit = async e => {
  e.preventDefault();
  const f = Object.fromEntries(new FormData(e.target));
  const msg = $("#lead-msg");
  if (!/^[6-9]\d{9}$/.test(f.phone.replace(/\D/g, "").slice(-10)))
    return msg.textContent = "❌ Enter a valid 10-digit mobile number.";
  if (new Date(f.move_date) < new Date(new Date().toDateString()))
    return msg.textContent = "❌ Move date cannot be in the past.";
  try {
    const r = await api("/api/leads", {method: "POST", body: JSON.stringify(f)});
    msg.innerHTML = `✅ ${r.message}<br>Lead #${r.lead_id} (${r.status}) → ` +
      r.vendors.map(v => `${esc(v.company)} ⭐${v.rating}`).join(", ");
  } catch (err) { msg.textContent = "❌ " + err.message; }
};
$("#load-my-leads").onclick = async () => {
  try {
    const leads = await api("/api/leads/mine");
    $("#my-leads").innerHTML = leads.map(l => `<div class="card">
      <b>#${l.id}</b> ${esc(l.from_city)} → ${esc(l.to_city)} · ${esc(l.home_size)} · ${esc(l.move_date)}
      <span class="badge">${l.status}</span><br>
      ${l.quotes.length ? l.quotes.map(q =>
        `💬 ${esc(q.company)}: ₹${q.amount.toLocaleString("en-IN")} ${esc(q.note)}`).join("<br>")
        : "No quotes yet"}</div>`).join("") || "No leads yet.";
  } catch (err) { $("#my-leads").textContent = "❌ " + err.message; }
};

/* Vendor dashboard: accept / reject / quote. */
async function vendorAction(id, action) {
  let body;
  if (action === "quote") {
    const amount = prompt("Quote amount (₹):"); if (!amount) return;
    body = JSON.stringify({amount: Number(amount), note: prompt("Note:") || ""});
  }
  try {
    await api(`/api/vendor/assignments/${id}/${action}`, {method: "POST", body});
    $("#load-assignments").click();
  } catch (err) { $("#vendor-msg").textContent = "❌ " + err.message; }
}
$("#load-assignments").onclick = async () => {
  try {
    const rows = await api("/api/vendor/assignments");
    $("#assignments").innerHTML = rows.map(a => `<div class="card">
      <b>Lead #${a.id}</b> ${esc(a.name)} · ${esc(a.phone)}<br>
      ${esc(a.from_city)} → ${esc(a.to_city)} · ${esc(a.home_size)} · ${esc(a.move_date)} · ${esc(a.services)}
      <span class="badge">${a.assignment_status}</span><br>
      <button onclick="vendorAction(${a.assignment_id},'accept')">Accept</button>
      <button onclick="vendorAction(${a.assignment_id},'reject')">Reject</button>
      <button onclick="vendorAction(${a.assignment_id},'quote')">Send quote</button>
      </div>`).join("") || "No assignments yet.";
  } catch (err) { $("#vendor-msg").textContent = "❌ " + err.message; }
};

/* Admin panel: filters, reassign, stats. */
$("#load-admin").onclick = async () => {
  const q = new URLSearchParams({city: $("#f-city").value,
    status: $("#f-status").value, date_from: $("#f-date").value});
  try {
    const leads = await api("/api/admin/leads?" + q);
    $("#admin-leads").innerHTML = leads.map(l => `<div class="card">
      <b>#${l.id}</b> ${esc(l.name)} ${esc(l.phone)} · ${esc(l.from_city)} → ${esc(l.to_city)}
      · ${esc(l.move_date)} <span class="badge">${l.status}</span><br>
      Vendors: ${l.assignments.map(a => `${esc(a.company)} (${esc(a.status)})`).join(", ") || "none"}
      <br><button onclick="reassign(${l.id})">Reassign / top-up vendors</button>
      </div>`).join("") || "No leads match.";
  } catch (err) { $("#admin-leads").textContent = "❌ " + err.message; }
};
async function reassign(id) {
  try { const r = await api(`/api/admin/leads/${id}/reassign`, {method: "POST"});
    alert("Added: " + (r.vendors_added.map(v => v.company).join(", ") || "none"));
    $("#load-admin").click();
  } catch (err) { alert(err.message); }
}
$("#load-stats").onclick = async () => {
  try {
    const s = await api("/api/admin/stats");
    const card = (k, v) => `<div class="stat"><b>${esc(v)}</b><span>${esc(k)}</span></div>`;
    $("#stats").innerHTML =
      card("Total leads", s.total_leads) +
      card("Active vendors", `${s.active_vendors}/${s.total_vendors}`) +
      card("Assignments", s.total_assignments) +
      card("Quotes", s.total_quotes) +
      card("Avg quote", "₹" + Number(s.avg_quote).toLocaleString("en-IN")) +
      card("By status", Object.entries(s.leads_by_status)
        .map(([k, v]) => `${k}: ${v}`).join(" · ") || "—") +
      card("Vendor load", s.vendor_load
        .map(v => `${v.company} (${v.city}): ${v.total_assigned}`).join(" · "));
  } catch (err) { $("#stats").textContent = "❌ " + err.message; }
};

/* Account */
$("#login-form").onsubmit = async e => {
  e.preventDefault();
  const f = Object.fromEntries(new FormData(e.target));
  try {
    const r = await api("/api/auth/login", {method: "POST", body: JSON.stringify(f)});
    localStorage.setItem("bmp_token", r.token);
    localStorage.setItem("bmp_user", `${r.name} (${r.role})`);
    $("#login-msg").textContent = "✅ Logged in as " + r.role; showWho();
  } catch (err) { $("#login-msg").textContent = "❌ " + err.message; }
};
$("#logout").onclick = async () => {
  try { await api("/api/auth/logout", {method: "POST"}); } catch (e) {}
  localStorage.clear(); showWho();
  $("#login-msg").textContent = "Logged out.";
};
document.querySelectorAll("[data-demo]").forEach(b => b.onclick = async () => {
  const [email, password] = b.dataset.demo.split("|");
  try {
    const r = await api("/api/auth/login",
      {method: "POST", body: JSON.stringify({email, password})});
    localStorage.setItem("bmp_token", r.token);
    localStorage.setItem("bmp_user", `${r.name} (${r.role})`);
    $("#login-msg").textContent = "✅ Logged in as " + r.role; showWho();
  } catch (err) { $("#login-msg").textContent = "❌ " + err.message; }
});
$("#reg-role").onchange = e =>
  $("#vendor-fields").hidden = e.target.value !== "vendor";
$("#register-form").onsubmit = async e => {
  e.preventDefault();
  const f = Object.fromEntries(new FormData(e.target));
  f.service_areas = (f.service_areas || "").split(",").map(s => s.trim()).filter(Boolean);
  try {
    await api("/api/auth/register", {method: "POST", body: JSON.stringify(f)});
    $("#register-msg").textContent = "✅ Registered. Now login.";
  } catch (err) { $("#register-msg").textContent = "❌ " + err.message; }
};
$("#load-notifications").onclick = async () => {
  try {
    const rows = await api("/api/notifications");
    $("#notifications").innerHTML =
      rows.map(n => `<li>${esc(n.created_at)} — ${esc(n.message)}</li>`).join("") || "<li>None</li>";
  } catch (err) { $("#notifications").textContent = "❌ " + err.message; }
};
