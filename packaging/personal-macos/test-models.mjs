// Run against the patched npm package in the built app, with disposable CLI settings.
import assert from "node:assert/strict";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";

const app = resolve(process.argv[2]);
const dist = join(app, "Contents/Resources/claude-acp/node_modules/@agentclientprotocol/claude-agent-acp/dist");
const home = await mkdtemp(join(tmpdir(), "kirocrew-models-"));
process.env.HOME = home;
process.env.CLAUDE_CONFIG_DIR = home;
try {
    const { sessionModelRows } = await import(pathToFileURL(join(dist, "session-model.js")));
    const { SettingsManager } = await import(pathToFileURL(join(dist, "settings.js")));
    const settings = new SettingsManager(home);
    const report = { sources: [{ source: "flagSettings", settings: { availableModels: ["runtime-choice"] } }] };
    const rows = async (source, configured = {}) => {
        const result = await sessionModelRows([], settings, configured, value => value, undefined, source);
        return result.models.map(model => model.value);
    };
    assert.deepEqual(await rows(report), ["default", "runtime-choice"]);
    assert.deepEqual(await rows(undefined, { availableModels: ["configured"] }), ["default", "configured"]);

    const policy = { availableModels: ["allowed", "blocked"], deniedModels: ["blocked"] };
    await settings.followCliPolicy(async () => policy, policy);
    assert.deepEqual(await rows(report), ["default", "allowed"]);
    console.log("CLI model settings, fallback, managed allowlist and managed denylist passed.");
} finally {
    await rm(home, { recursive: true, force: true });
}
