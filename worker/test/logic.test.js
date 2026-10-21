import assert from "node:assert/strict";
import { test } from "node:test";

import { handle, isOpenWeek, parseTweetUrl, tweetTime, weekStart } from "../src/logic.js";

const MNL = 8 * 3600e3;
const manila = (y, mo, d, h = 0, mi = 0, s = 0) => Date.UTC(y, mo - 1, d, h, mi, s) - MNL;
const idAt = (ms) => ((BigInt(ms) - 1288834974657n) << 22n).toString();
const toHex = (buf) => Buffer.from(buf).toString("hex");

const MON_APPEAL = manila(2026, 10, 26, 9, 12);
const THU = manila(2026, 10, 22, 20);
const MEMBERS = { "111": "Handle_Mark", "222": "handle_a", "333": "handle_b" };

test("weekStart at Mon 00:00:00 and Sun 23:59:59 Manila", () => {
  assert.equal(weekStart(manila(2026, 10, 19)), manila(2026, 10, 19));
  assert.equal(weekStart(manila(2026, 10, 25, 23, 59, 59)), manila(2026, 10, 19));
  assert.equal(weekStart(manila(2026, 10, 26)), manila(2026, 10, 26));
});

test("appeal window closes Tue 00:00", () => {
  assert.ok(isOpenWeek(THU, manila(2026, 10, 26, 23, 59)));
  assert.ok(!isOpenWeek(THU, manila(2026, 10, 27, 0, 10)));
  assert.ok(!isOpenWeek(manila(2026, 10, 8), MON_APPEAL));
  assert.ok(isOpenWeek(THU, manila(2026, 10, 27, 0, 10), 2)); // 48h option
});

test("tweet IDs and URLs", () => {
  assert.equal(new Date(tweetTime("1585841080431321088")).toISOString().slice(0, 10), "2022-10-28");
  assert.deepEqual(parseTweetUrl("https://twitter.com/Handle_A/status/123?s=20"), { handle: "handle_a", id: "123" });
  assert.equal(parseTweetUrl("https://example.com/x"), null);
});

// --- end-to-end through handle() with real Ed25519 signatures ---------------

const keys = await crypto.subtle.generateKey({ name: "Ed25519" }, true, ["sign", "verify"]);
const env = {
  DISCORD_PUBLIC_KEY: toHex(await crypto.subtle.exportKey("raw", keys.publicKey)),
  MEMBERS: JSON.stringify(MEMBERS),
  GH_REPO: "mark/weekly-tweet-watcher",
  GH_TOKEN: "gh-secret",
};

async function signed(body, { tamper = false } = {}) {
  const ts = "1761400000";
  const text = JSON.stringify(body);
  const sig = toHex(await crypto.subtle.sign("Ed25519", keys.privateKey, new TextEncoder().encode(ts + text)));
  return new Request("https://worker.test/", {
    method: "POST",
    headers: { "X-Signature-Ed25519": sig, "X-Signature-Timestamp": ts },
    body: tamper ? text.replace("submit", "vouch!") : text,
  });
}

function harness(status = 204) {
  const calls = [], waits = [];
  const fetchImpl = async (url, init) => { calls.push({ url, init }); return new Response(null, { status }); };
  const ctx = { waitUntil: (p) => waits.push(p) };
  return { calls, waits, ctx, fetchImpl };
}

const command = (name, options, uid = "111") => ({
  type: 2, token: "itoken", application_id: "app",
  member: { user: { id: uid } }, data: { name, options },
});

async function run(body, now = MON_APPEAL, opts = {}) {
  const h = harness(opts.status);
  const res = await handle(await signed(body, opts), env, h.ctx, { now, fetchImpl: h.fetchImpl });
  await Promise.all(h.waits);
  return { res, json: res.status === 200 ? await res.json() : null, ...h };
}

test("unsigned or tampered requests get 401", async () => {
  const bare = new Request("https://worker.test/", { method: "POST", body: "{}" });
  assert.equal((await handle(bare, env, harness().ctx)).status, 401);
  const { res } = await run(command("submit", []), MON_APPEAL, { tamper: true });
  assert.equal(res.status, 401);
});

test("PING gets PONG", async () => {
  assert.deepEqual((await run({ type: 1 })).json, { type: 1 });
});

test("valid /submit defers and dispatches to GitHub", async () => {
  const url = `https://x.com/handle_mark/status/${idAt(THU)}`;
  const { json, calls } = await run(command("submit", [{ name: "url", value: url }]));
  assert.deepEqual(json, { type: 5, data: { flags: 64 } });
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, "https://api.github.com/repos/mark/weekly-tweet-watcher/dispatches");
  assert.equal(calls[0].init.headers.Authorization, "Bearer gh-secret");
  const sent = JSON.parse(calls[0].init.body);
  assert.equal(sent.event_type, "verify-proof");
  assert.deepEqual(sent.client_payload, { action: "submit", url, tweet_id: idAt(THU), discord_id: "111", token: "itoken" });
});

test("fast checks reply ephemerally without calling GitHub", async () => {
  const cases = [
    [command("submit", [{ name: "url", value: "hello" }]), "That isn't a tweet link."],
    [command("submit", [{ name: "url", value: `x.com/handle_a/status/${idAt(THU)}` }], "999"), "You're not in the pact."],
    [command("submit", [{ name: "url", value: `x.com/handle_a/status/${idAt(THU)}` }]), "That tweet isn't from your account."],
    [command("submit", [{ name: "url", value: `x.com/handle_mark/status/${idAt(manila(2026, 10, 8, 12))}` }]),
      "That tweet is from Oct 8; that week is closed."],
    [command("vouch", [{ name: "member", value: "111" }]), "You can't vouch for yourself."],
    [command("vouch", [{ name: "member", value: "999" }]), "That person isn't in the pact."],
  ];
  for (const [body, expected] of cases) {
    const { json, calls } = await run(body);
    assert.deepEqual(json, { type: 4, data: { content: expected, flags: 64 } });
    assert.equal(calls.length, 0);
  }
});

test("last week's tweet at Tue 00:10 is closed", async () => {
  const url = `https://x.com/handle_mark/status/${idAt(THU)}`;
  const { json } = await run(command("submit", [{ name: "url", value: url }]), manila(2026, 10, 27, 0, 10));
  assert.match(json.data.content, /that week is closed/);
});

test("valid /vouch dispatches", async () => {
  const { json, calls } = await run(command("vouch", [{ name: "member", value: "111" }], "222"));
  assert.equal(json.type, 5);
  assert.deepEqual(JSON.parse(calls[0].init.body).client_payload,
    { action: "vouch", discord_id: "222", target_id: "111", token: "itoken" });
});

test("failed GitHub dispatch edits the deferred reply", async () => {
  const url = `https://x.com/handle_mark/status/${idAt(THU)}`;
  const { calls } = await run(command("submit", [{ name: "url", value: url }]), MON_APPEAL, { status: 401 });
  assert.equal(calls.length, 2);
  assert.equal(calls[1].url, "https://discord.com/api/v10/webhooks/app/itoken/messages/@original");
  assert.match(JSON.parse(calls[1].init.body).content, /GitHub 401/);
});
