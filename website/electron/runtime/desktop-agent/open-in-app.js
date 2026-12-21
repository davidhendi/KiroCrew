"use strict";

// The desktop agent's `open_in_app`: bring the main window up on a session or a
// dashboard page, at the panel's request (ipc.js `desktop-agent:open-in-app`).
//
// The gateway names the target (a session the owner's sidebar lists, or a page of
// the dashboard's location index) and the panel passes it on. The shell checks it
// again here and opens it through the paths the Crew Companion's "Open session"
// already takes (dashboard-session.js), so nothing new is drawn: the window comes
// forward on a screen it already has. It sends nothing to a session and changes no
// setting.

const ROUTE_MAX_CHARS = 512;
// The longest key the gateway keeps (MAX_SLOT_KEY_CHARS, dashboard/slot_buffers.py).
const SESSION_KEY_MAX_CHARS = 249;
const SESSION_KEY_CHARS = new Set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._:-");

/**
 * Whether *key* is a slot key the gateway can hold (`_normalize_slot_key`,
 * state_parts/slot_directory.py): a name typed with a leading "-", "_" or "." keeps it.
 * A `kirocrew://` link's rule (deep-link.js `isSlotKey`) is narrower: that text comes
 * from outside the app, this key from the gateway's own session list.
 */
function isSessionKey(key) {
  if (typeof key !== "string" || key.length === 0 || key.length > SESSION_KEY_MAX_CHARS) return false;
  return [...key].every((ch) => SESSION_KEY_CHARS.has(ch));
}

/**
 * Whether *route* is a path inside the dashboard at *base*: absolute, never
 * "//host", no backslash, fragment or control character, not an API path, and
 * still on the dashboard's origin once resolved against it.
 */
function isDashboardRoute(route, base) {
  if (typeof route !== "string" || route.length > ROUTE_MAX_CHARS) return false;
  if (!route.startsWith("/") || route.startsWith("//")) return false;
  for (const ch of route) {
    const code = ch.codePointAt(0);
    if (ch === "\\" || ch === "#" || code < 0x20 || code === 0x7f) return false;
  }
  if (route === "/api" || route.startsWith("/api/") || route.startsWith("/api?")) return false;
  try {
    const origin = new URL(base).origin;
    return new URL(route, base).origin === origin;
  } catch {
    return false;
  }
}

/**
 * The checked target of a panel's open request, or null.
 *
 * @param {unknown} request `{ kind: "session", target: slotKey }` or
 *   `{ kind: "location", target: route }`.
 * @param {string} base the backend URL.
 * @returns {{ kind: "session"|"location", target: string } | null}
 */
function checkedTarget(request, base) {
  if (!request || typeof request !== "object") return null;
  const { kind, target } = request;
  if (kind === "session" && isSessionKey(target)) return { kind, target };
  if (kind === "location" && isDashboardRoute(target, base)) return { kind, target };
  return null;
}

/**
 * The shell's open for the panel: answers true once the window came forward on the
 * target, false for a target it refused, a request past its end (the gateway has
 * already told the agent that nothing answered) or a window that could not take it.
 *
 * @param {object} deps
 * @param {() => object|null} deps.getWindow the dashboard window to raise
 * @param {string} deps.base the backend URL
 * @param {Function} deps.openSession dashboard-session.js `openDashboardSession`
 * @param {Function} deps.openRoute dashboard-session.js `openDashboardRoute`
 * @param {{ showApp?: () => void, focusApp?: () => void }} [deps.surface]
 * @param {() => number} [deps.now] epoch milliseconds, the clock of `request.expiresAt`
 * @returns {(request: unknown) => boolean}
 */
function createOpenInApp({ getWindow, base, openSession, openRoute, surface = {}, now = Date.now }) {
  return (request) => {
    const checked = checkedTarget(request, base);
    if (!checked || !(request.expiresAt > now())) return false;
    const win = getWindow();
    if (checked.kind === "session") return openSession(win, base, checked.target, surface) === true;
    return openRoute(win, base, checked.target, surface) === true;
  };
}

module.exports = { checkedTarget, createOpenInApp, isDashboardRoute, isSessionKey };
