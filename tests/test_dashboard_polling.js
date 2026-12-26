"use strict";
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { test } = require("node:test");
const vm = require("node:vm");

const source = readFileSync(join(__dirname, "..", "apipulse", "static", "app.js"), "utf8");
const settle = () => new Promise(resolve => setImmediate(resolve));

function dashboard(up) {
    return {
        summary: { total: 3, up, down: 3 - up, open_incidents: 3 - up },
        interval_seconds: 20,
        monitors: [],
        incidents: [],
    };
}

// Exercise the actual dashboard script with deterministic fetch completion order.
function mountDashboard() {
    class Element {
        constructor() { this.children = []; this.handlers = {}; this.value = ""; }
        set textContent(value) { this.value = String(value); }
        get textContent() { return this.value; }
        append(child) { this.children.push(child); }
        replaceChildren() { this.children = []; }
        setAttribute() {}
        addEventListener(type, handler) { this.handlers[type] = handler; }
    }

    const elements = new Map();
    const element = id => {
        if (!elements.has(id)) elements.set(id, new Element());
        return elements.get(id);
    };
    const requests = [];
    let poll;
    const context = {
        document: {
            getElementById: element,
            createElement: () => new Element(),
            querySelectorAll: () => [],
        },
        fetch(path, opts = {}) {
            return new Promise((resolve, reject) => {
                requests.push({
                    path,
                    method: opts.method || "GET",
                    respond: body => resolve({ ok: true, json: async () => body }),
                    fail: reject,
                });
            });
        },
        setInterval(callback) { poll = callback; },
    };
    vm.runInNewContext(source, context, { filename: "app.js" });
    return { element, requests, poll: () => poll(),
        refresh: () => element("refresh").handlers.click() };
}

test("an older poll cannot replace results from a completed manual check", async () => {
    const app = mountDashboard();
    assert.equal(app.requests[0].path, "/api/dashboard");
    const manual = app.refresh();
    assert.equal(app.requests[1].path, "/api/checks/run");
    assert.equal(app.requests[1].method, "POST");
    app.requests[1].respond(dashboard(3));
    await manual;
    app.requests[0].respond(dashboard(0));
    await settle();
    assert.equal(app.element("up").textContent, "3");
    assert.equal(app.element("down").textContent, "0");

    // Polling still works normally after the manual operation.
    const next = app.poll();
    app.requests[2].respond(dashboard(2));
    await next;
    assert.equal(app.element("up").textContent, "2");
});

test("overlapping polls keep the newest response", async () => {
    const app = mountDashboard();
    const recent = app.poll();
    app.requests[1].respond(dashboard(2));
    await recent;
    app.requests[0].respond(dashboard(0));
    await settle();
    assert.equal(app.element("up").textContent, "2");
});

test("an obsolete poll error cannot overwrite successful manual feedback", async () => {
    const app = mountDashboard();
    const manual = app.refresh();
    app.requests[1].respond(dashboard(3));
    await manual;
    app.requests[0].fail(new Error("old network failure"));
    await settle();
    assert.match(app.element("feedback").textContent, /^Checks completed at /);
});

test("a failure from the current poll is still shown", async () => {
    const app = mountDashboard();
    app.requests[0].fail(new Error("network failure"));
    await settle();
    assert.equal(app.element("feedback").textContent, "Could not load dashboard. network failure");
});
