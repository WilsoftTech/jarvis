// Offline tests for the view's pure logic. Run with `npm test` (Node strips the TypeScript types).
import { test } from "node:test";
import assert from "node:assert/strict";
import { choose, dictate, emptyDraft } from "../src/app/draft.ts";
import { CORE_STATES, deriveCore, settle, SUCCESS_MS, coreLabel } from "../src/app/coreState.ts";
import { detectProvider, DEFAULT_SETTINGS, PROFILES, SETTLE_MS, greeting, lowerQuality, parseSettings, voiceRoute } from "../src/app/settings.ts";

test("dictation fills an empty box and leaves identical text alone", () => {
  const first = dictate(emptyDraft, "First question?");
  assert.deepEqual(first, { text: "First question?", pending: null });
  assert.equal(dictate(first, first.text), first);
  assert.equal(dictate(first, " "), first);
});

test("a second dictation cannot overwrite a draft or a pending choice", () => {
  const original = { text: "  My draft  ", pending: null };
  const held = dictate(original, "Another question");
  assert.deepEqual(held, { text: original.text, pending: "Another question" });
  assert.equal(dictate(held, "Late result"), held);
  assert.deepEqual(choose({ ...held, text: "New edit" }, false), { text: "New edit", pending: null });
  assert.deepEqual(choose(held, true), { text: "Another question", pending: null });
  assert.deepEqual(choose(emptyDraft, true), emptyDraft);
});

const base = {
  connected: true, phase: "ready", stage: "off", taskStage: "off",
  stepStatuses: [], reviewing: 0, outcome: "",
};
const core = over => deriveCore({ ...base, ...over });

test("ready host is idle", () => assert.equal(core({}), "idle"));

test("a lost host is disconnected whatever the last snapshot said", () => {
  for (const phase of ["ready", "review", "running", "answer", "failed", "stopped"])
    for (const taskStage of ["off", "planning", "running"])
      assert.equal(core({ connected: false, phase, taskStage, stepStatuses: ["ok"] }), "disconnected");
});

test("emergency stop and unusable data are errors, above every activity", () => {
  assert.equal(core({ phase: "stopped", stage: "listening", taskStage: "running" }), "error");
  assert.equal(core({ phase: "unavailable" }), "error");
});

test("reviews wait for approval", () => {
  assert.equal(core({ phase: "review" }), "awaiting_approval");
  assert.equal(core({ taskStage: "running", reviewing: 2, stepStatuses: ["ok", "review"] }), "awaiting_approval");
});

test("microphone stages", () => {
  for (const stage of ["opening", "wake", "listening"]) assert.equal(core({ stage }), "listening");
  assert.equal(core({ stage: "speaking" }), "speaking");
  assert.equal(core({ stage: "transcribing" }), "thinking");
  assert.equal(core({ stage: "looking" }), "thinking");
  assert.equal(core({ stage: "closing" }), "idle");
});

test("work in progress", () => {
  assert.equal(core({ phase: "running" }), "thinking");
  assert.equal(core({ taskStage: "planning" }), "thinking");
  assert.equal(core({ taskStage: "running", stepStatuses: ["running"] }), "executing");
});

test("results", () => {
  assert.equal(core({ phase: "answer" }), "success");
  assert.equal(core({ phase: "failed" }), "error");
  assert.equal(core({ stepStatuses: ["ok", "ok"], outcome: "Done" }), "success");
  assert.equal(core({ stepStatuses: ["ok", "failed"], outcome: "Stopped" }), "error");
  assert.equal(core({ stepStatuses: ["ok", "expired"] }), "error");
  assert.equal(core({ stepStatuses: ["ok", "declined"], outcome: "Declined" }), "idle");
  assert.equal(core({ outcome: "No plan" }), "idle");
});

test("every derived state has a label", () => {
  for (const s of CORE_STATES) assert.ok(coreLabel[s].length > 0);
});

test("success settles to idle and nothing else does", () => {
  assert.equal(settle("success", 0), "success");
  assert.equal(settle("success", SUCCESS_MS), "idle");
  for (const s of CORE_STATES.filter(s => s !== "success")) assert.equal(settle(s, 1e9), s);
});

test("settings accept only known values", () => {
  assert.deepEqual(parseSettings(null), DEFAULT_SETTINGS);
  assert.deepEqual(parseSettings("not json"), DEFAULT_SETTINGS);
  assert.deepEqual(parseSettings("[]"), DEFAULT_SETTINGS);
  assert.deepEqual(parseSettings('{"quality":"ultra","startup":"no","motion":1}'), DEFAULT_SETTINGS);
  assert.deepEqual(parseSettings('{"quality":"cinematic","startup":false,"motion":"reduce","x":1}'),
    { route: null, voiceCloud: false, quality: "cinematic", startup: false, autoListen: false, motion: "reduce" });
  assert.equal(parseSettings('{"autoListen":"true"}').autoListen, false);
  assert.equal(parseSettings('{"autoListen":true}').autoListen, true);
});

test("default quality is the lightest", () => {
  assert.equal(DEFAULT_SETTINGS.quality, "performance");
  assert.ok(PROFILES.performance.particles < PROFILES.balanced.particles);
  assert.ok(PROFILES.balanced.particles < PROFILES.cinematic.particles);
  assert.equal(PROFILES.performance.bloom, false);
  assert.ok(PROFILES.performance.fps <= 15);
});

test("performance holds a still frame once a calm state settles", () => {
  // Each presented WebGL frame costs about 1 % of a core in WebView2 on the reference laptop.
  assert.equal(PROFILES.performance.restFps, 0);
  assert.ok(SETTLE_MS > 0 && SETTLE_MS <= 3000);
  for (const p of Object.values(PROFILES)) {
    assert.ok(p.restFps <= p.calmFps && p.calmFps <= p.fps);
  }
});

test("quality only steps down", () => {
  assert.equal(lowerQuality("cinematic"), "balanced");
  assert.equal(lowerQuality("balanced"), "performance");
  assert.equal(lowerQuality("performance"), "performance");
});

test("greeting follows the local hour", () => {
  assert.equal(greeting(5), "Good morning");
  assert.equal(greeting(11), "Good morning");
  assert.equal(greeting(12), "Good afternoon");
  assert.equal(greeting(17), "Good afternoon");
  assert.equal(greeting(18), "Good evening");
  assert.equal(greeting(0), "Good evening");
  assert.equal(greeting(4), "Good evening");
});

test("model destinations keep provider boundaries", () => {
  for (const route of ["local", "openai/gpt-5-mini", "openrouter/openrouter/free", "openrouter/org/model:free"]) {
    assert.equal(parseSettings(JSON.stringify({ route })).route, route);
  }
  for (const route of ["other/example", "gemini/../other", "openai/sk-example", "xai/", "openai/a?url=b"]) {
    assert.equal(parseSettings(JSON.stringify({ route })).route, null);
  }
});

test("only distinctive key prefixes select a destination", () => {
  for (const [prefix, provider] of Object.entries({
    "sk-or-v1-": "openrouter", "sk-proj-": "openai", "sk-svcacct-": "openai",
    "sk-ant-api03-": "anthropic", "AIza": "gemini", "AQ.": "gemini", "xai-": "xai", "gsk_": "groq",
  })) assert.equal(detectProvider(prefix + "synthetic-fixture-only"), provider);
  for (const key of ["sk-proj-", "sk-ambiguous-example-only", "unknown-key-format", "gsk_incomplete key value"]) {
    assert.equal(detectProvider(key), null);
  }
});

test("a hosted model answers speech only after its own opt-in", () => {
  const saved = parseSettings('{"route":"openai/gpt-5-mini"}');
  assert.equal(saved.voiceCloud, false);
  assert.equal(voiceRoute(saved), "");
  assert.equal(voiceRoute({ ...saved, voiceCloud: true }), "openai/gpt-5-mini");
  assert.equal(voiceRoute({ route: "local", voiceCloud: true }), "");
  assert.equal(voiceRoute({ route: null, voiceCloud: true }), "");
  assert.equal(parseSettings('{"voiceCloud":"true"}').voiceCloud, false);
});
