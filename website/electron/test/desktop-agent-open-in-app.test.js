"use strict";

// The desktop agent's open_in_app in the shell (runtime/desktop-agent/open-in-app.js)
// and the route open it shares with the Crew Companion's "Open session"
// (dashboard-session.js `openDashboardRoute`): a target is checked again here, a
// session opens through `openDashboardSession`, a dashboard page through
// `openDashboardRoute`, and nothing moves for a target or a window that cannot take it.

const { describe, it } = require("node:test");
const assert = require("node:assert/strict");

const { readFileSync } = require("node:fs");
const path = require("node:path");

const { dashboardWindowFor, openDashboardRoute, openDashboardSession } = require("../dashboard-session");
const { checkedTarget, createOpenInApp, isDashboardRoute } = require("../runtime/desktop-agent/open-in-app");
const slotKeys = require("../../../test/fixtures/gateway_slot_keys.json");

const BASE = "http://127.0.0.1:7777";
const NOW = 1000;
const SESSION = { kind: "session", target: "chat-7", expiresAt: NOW + 1 };
const PAGE = { kind: "location", target: "/settings", expiresAt: NOW + 1 };

function dashboardWindow({ url = `${BASE}/chat?token=t`, destroyed = false, minimized = false } = {}) {
  const calls = [];
  const wc = {
    isDestroyed: () => false,
    getURL: () => url,
    send: (channel, route) => calls.push(["send", channel, route]),
  };
  return {
    calls,
    _mcView: { webContents: wc },
    isDestroyed: () => destroyed,
    isMinimized: () => minimized,
    restore: () => calls.push(["restore"]),
    show: () => calls.push(["show"]),
    focus: () => calls.push(["focus"]),
    once: () => {},
    off: () => {},
  };
}

describe("the target check", () => {
  it("takes a slot key as a session and an in-app path as a location", () => {
    assert.deepEqual(checkedTarget({ kind: "session", target: "chat-7" }, BASE), {
      kind: "session",
      target: "chat-7",
    });
    assert.deepEqual(checkedTarget({ kind: "location", target: "/settings/agent?highlight=key%3Ax" }, BASE), {
      kind: "location",
      target: "/settings/agent?highlight=key%3Ax",
    });
  });

  it("takes every key the gateway's fold can make", () => {
    const opens = (target) => assert.deepEqual(checkedTarget({ kind: "session", target }, BASE), { kind: "session", target });
    for (const ch of slotKeys.chars) {
      opens(ch);
      opens(`${ch}a`);
    }
    opens("a".repeat(slotKeys.max_chars));
    assert.equal(checkedTarget({ kind: "session", target: "a".repeat(slotKeys.max_chars + 1) }, BASE), null);
  });

  it("refuses anything else", () => {
    const refused = [
      null,
      "session:chat-7",
      { kind: "session", target: "../x" },
      { kind: "session", target: "" },
      { kind: "session", target: 7 },
      { kind: "page", target: "/chat" },
      { kind: "location", target: "chat" },
      { kind: "location", target: "//elsewhere/x" },
      // Same host and port, but a network-path reference, never a dashboard path.
      { kind: "location", target: "//127.0.0.1:7777/chat" },
      { kind: "location", target: "/a\\b" },
      { kind: "location", target: "/chat#x" },
      { kind: "location", target: "/chat\nx" },
      { kind: "location", target: "/api/sessions" },
      { kind: "location", target: "/api" },
      { kind: "location", target: "/" + "a".repeat(600) },
    ];
    for (const request of refused) assert.equal(checkedTarget(request, BASE), null, JSON.stringify(request));
    assert.equal(isDashboardRoute("/chat", "not a url"), false);
  });
});

describe("the open", () => {
  it("opens a session through the session open and a page through the route open", () => {
    const seen = [];
    const win = {};
    const open = createOpenInApp({
      getWindow: () => win,
      base: BASE,
      openSession: (...args) => seen.push(["session", ...args]) && true,
      openRoute: (...args) => seen.push(["route", ...args]) && true,
      surface: { tag: "surface" },
      now: () => NOW,
    });
    assert.equal(open(SESSION), true);
    assert.equal(open({ ...PAGE, target: "/capabilities?tab=crews" }), true);
    assert.equal(open({ ...PAGE, target: "//x" }), false);
    assert.deepEqual(seen, [
      ["session", win, BASE, "chat-7", { tag: "surface" }],
      ["route", win, BASE, "/capabilities?tab=crews", { tag: "surface" }],
    ]);
  });

  it("answers false when the window could not take it", () => {
    const open = createOpenInApp({
      getWindow: () => null,
      base: BASE,
      openSession: openDashboardSession,
      openRoute: openDashboardRoute,
      now: () => NOW,
    });
    assert.equal(open(SESSION), false);
    assert.equal(open(PAGE), false);
  });

  it("raises the real window on the session's chat route", () => {
    const win = dashboardWindow();
    const open = createOpenInApp({
      getWindow: () => win,
      base: BASE,
      openSession: openDashboardSession,
      openRoute: openDashboardRoute,
      now: () => NOW,
    });
    assert.equal(open(SESSION), true);
    assert.deepEqual(win.calls, [["show"], ["focus"], ["send", "navigate", "/chat?sid=chat-7"]]);
  });
});

describe("the window an open goes to", () => {
  const OTHER = "http://127.0.0.1:8888/chat?token=t";
  const opener = (focused, main) => createOpenInApp({
    getWindow: () => dashboardWindowFor(
      // As window-lifecycle.js answers: the main window when none of ours is in front.
      { focusedDashboardWindow: () => focused || (main && !main.isDestroyed() ? main : undefined), getMainWindow: () => main },
      BASE,
    ),
    base: BASE,
    openSession: openDashboardSession,
    openRoute: openDashboardRoute,
    now: () => NOW,
  });
  const shown = (route) => [["show"], ["focus"], ["send", "navigate", route]];

  it("is the focused one while it shows this gateway's dashboard", () => {
    const [focused, main] = [dashboardWindow(), dashboardWindow()];
    assert.equal(opener(focused, main)(SESSION), true);
    assert.deepEqual(focused.calls, shown("/chat?sid=chat-7"));
    assert.deepEqual(main.calls, []);
  });

  it("is the main one when the window in front shows another gateway, or still loads", () => {
    for (const url of [OTHER, "file:///loading.html", ""]) {
      for (const [request, route] of [[SESSION, "/chat?sid=chat-7"], [PAGE, "/settings"]]) {
        const [focused, main] = [dashboardWindow({ url }), dashboardWindow()];
        assert.equal(opener(focused, main)(request), true, url);
        assert.deepEqual(main.calls, shown(route));
        assert.deepEqual(focused.calls, []);
      }
    }
  });

  it("restores a minimised main window, and shows a hidden one or one on another Space where it is", () => {
    const minimized = dashboardWindow({ minimized: true });
    assert.equal(opener(null, minimized)(SESSION), true);
    assert.deepEqual(minimized.calls, [["restore"], ...shown("/chat?sid=chat-7")]);
    // The close button hides it, and one on another Space is just not in view: `show` and
    // `focus` bring both back. The fake throws on any call that would move the window.
    const away = dashboardWindow();
    assert.equal(opener(dashboardWindow({ url: OTHER }), away)(SESSION), true);
    assert.deepEqual(away.calls, shown("/chat?sid=chat-7"));
  });

  it("moves nothing and answers false while the main window loads, shows another origin or is gone", () => {
    for (const main of [
      dashboardWindow({ url: "file:///loading.html" }),
      dashboardWindow({ url: OTHER }),
      dashboardWindow({ destroyed: true }),
      null,
    ]) {
      for (const request of [SESSION, PAGE]) {
        const focused = dashboardWindow({ url: OTHER });
        assert.equal(opener(focused, main)(request), false);
        assert.deepEqual([...focused.calls, ...(main ? main.calls : [])], []);
      }
    }
  });

  it("is chosen by that one rule for the panel, the Crew Companion and the app windows", () => {
    const main = readFileSync(path.join(__dirname, "..", "main.js"), "utf8");
    assert.match(main, /createOpenInApp\(\{\s*getWindow: \(\) => dashboardWindowFor\(windows, BACKEND_URL\),/);
    assert.match(main, /getDashboardWindow: \(\) => dashboardWindowFor\(windows, BACKEND_URL\),/);
    assert.match(main, /openDashboardSession\(\s*dashboardWindowFor\(windows, BACKEND_URL\), BACKEND_URL,/);
  });
});

describe("a request past its end", () => {
  it("opens nothing, and neither does one without an end", () => {
    const win = dashboardWindow();
    const open = createOpenInApp({
      getWindow: () => win, base: BASE, openSession: openDashboardSession, openRoute: openDashboardRoute, now: () => NOW,
    });
    for (const expiresAt of [NOW, NOW - 1, undefined, "soon", NaN]) {
      assert.equal(open({ ...SESSION, expiresAt }), false, String(expiresAt));
      assert.equal(open({ ...PAGE, expiresAt }), false, String(expiresAt));
    }
    assert.deepEqual(win.calls, []);
  });
});

describe("the route open", () => {
  it("raises the dashboard and routes it", () => {
    const order = [];
    const win = dashboardWindow();
    const hooks = { showApp: () => order.push("showApp"), focusApp: () => order.push("focusApp") };
    assert.equal(openDashboardRoute(win, BASE, "/settings/about", hooks), true);
    assert.deepEqual(win.calls, [["show"], ["focus"], ["send", "navigate", "/settings/about"]]);
    assert.deepEqual(order, ["showApp", "focusApp"]);
  });

  it("moves nothing for a window that is not showing the dashboard", () => {
    for (const win of [
      dashboardWindow({ url: "https://example.com/" }),
      dashboardWindow({ url: "file:///loading.html" }),
      dashboardWindow({ destroyed: true }),
      { isDestroyed: () => false, _mcView: null },
      null,
    ]) {
      assert.equal(openDashboardRoute(win, BASE, "/settings"), false);
      if (win && win.calls) assert.deepEqual(win.calls, []);
    }
  });

  it("refuses a route that is not an in-app path", () => {
    const win = dashboardWindow();
    for (const route of ["", "settings", "//host/x", 3, null]) {
      assert.equal(openDashboardRoute(win, BASE, route), false, String(route));
    }
    assert.deepEqual(win.calls, []);
  });
});
