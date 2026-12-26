"use strict";
const $ = (id) => document.getElementById(id);
let busy = false;
// Only the most recent poll may update the dashboard; manual actions invalidate in-flight polls.
let pollGeneration = 0;
function fmt(value, suffix = "") { return value === null || value === undefined ? "—" : value + suffix; }
function date(value) { return value ? new Date(value).toLocaleString() : "—"; }
function add(parent, tag, value, cls) {
    const el = document.createElement(tag);
    if (value !== undefined) el.textContent = value;
    if (cls) el.className = cls;
    parent.append(el);
    return el;
}
async function request(path, opts = {}) {
    const res = await fetch(path, opts);
    if (!res.ok) throw Error("Request failed: HTTP " + res.status);
    return await res.json();
}
function feedback(message, error = false) { $("feedback").textContent = message; $("feedback").className = error ? "error" : ""; }
function render(data) {
    for (const field of ["total", "up", "down"]) $(field).textContent = data.summary[field];
    $("open").textContent = data.summary.open_incidents;
    $("auto-label").textContent = "Checks every " + data.interval_seconds + "s";
    const grid = $("monitors");
    grid.replaceChildren();
    for (const item of data.monitors) {
        const card = add(grid, "article", undefined, "monitor");
        const title = add(card, "div", undefined, "monitor-title");
        add(title, "h3", item.name);
        add(title, "span", item.status, "status " + item.status);
        add(card, "p", "GET " + item.path, "path");
        const stats = add(card, "div", undefined, "monitor-stats");
        for (const [label, value] of [["Sample uptime", fmt(item.uptime_pct, "%")], ["Mean latency", fmt(item.avg_latency_ms, " ms")]]) {
            const group = add(stats, "div"); add(group, "small", label); add(group, "strong", value);
        }
        const history = add(card, "div", undefined, "history");
        history.setAttribute("aria-label", "Last " + item.sample_count + " checks");
        for (let n=0;n<30-item.history.length;n++) add(history, "i");
        for (const sample of item.history) {
            const bar = add(history, "i", undefined, sample.healthy ? "up" : "down");
            bar.title = date(sample.checked_at) + ": " + (sample.status_code ? "HTTP " + sample.status_code : sample.error) + ", " + sample.latency_ms + " ms";
        }
        const caption = add(card, "div", undefined, "history-caption"); add(caption, "span", "Older"); add(caption, "span", item.sample_count + "/30 samples · Latest");
        const last = item.latest;
        add(card, "p", last ? "Latest: " + (last.status_code ? "HTTP " + last.status_code : last.error) + " · " + last.latency_ms + " ms · " + date(last.checked_at) : "No checks yet", "latest");
        const btn = add(card, "button", item.fixture_down ? "Restore demo service" : "Simulate demo outage", "fixture-btn");
        btn.disabled = busy;
        btn.addEventListener("click", () => changeFixture(item.id, item.fixture_down ? "up" : "down"));
    }
    const body = $("incidents"); body.replaceChildren();
    if (!data.incidents.length) { const cell = add(add(body, "tr"), "td", "No incidents recorded. Try simulating an outage.", "empty"); cell.colSpan=5; }
    for (const incident of data.incidents) {
        const tr = add(body, "tr"); add(tr,"td",incident.monitor_name);
        const cell = add(tr,"td"); add(cell,"span",incident.resolved_at ? "Resolved" : "Open","status " + (incident.resolved_at ? "up" : "down"));
        add(tr,"td",date(incident.opened_at)); add(tr,"td",date(incident.resolved_at)); add(tr,"td",incident.cause);
    }
}
function setBusy(value) {
    if (value) pollGeneration++;
    busy=value;
    $("refresh").disabled=value;
    document.querySelectorAll(".fixture-btn").forEach(b => b.disabled=value);
}
async function runChecks() {
    if (busy) return;
    setBusy(true); feedback("Checking local services…");
    try { render(await request("/api/checks/run",{method:"POST"})); feedback("Checks completed at " + new Date().toLocaleTimeString()); }
    catch(e) { feedback(e.message,true); } finally { setBusy(false); }
}
async function changeFixture(id, state) {
    if (busy) return;
    setBusy(true); feedback("Updating synthetic service…");
    try {
        await request("/api/fixtures/"+encodeURIComponent(id),{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({state})});
        render(await request("/api/checks/run",{method:"POST"}));
        feedback("Demo service "+id+" is now "+state+". Check and incident history updated.");
    } catch(e) { feedback(e.message,true); } finally { setBusy(false); }
}
async function load() {
    if (busy) return;
    const generation = ++pollGeneration;
    try {
        const data=await request("/api/dashboard");
        if (!busy && generation === pollGeneration) render(data);
    } catch(e) {
        if (!busy && generation === pollGeneration) feedback("Could not load dashboard. "+e.message,true);
    }
}
$("refresh").addEventListener("click",runChecks);
load(); setInterval(load,5000);
