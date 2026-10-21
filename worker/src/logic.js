// Discord interactions endpoint for /submit and /vouch.
// Answers within Discord's 3-second limit and hands real work to GitHub Actions.

const enc = new TextEncoder();
const hex = (h) => new Uint8Array(h.match(/../g).map((b) => parseInt(b, 16)));
const MNL = 8 * 3600e3, DAY = 864e5, WEEK = 7 * DAY;
const X_EPOCH = 1288834974657n;
const EPHEMERAL = 64;
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export async function verifySig(req, body, publicKey) {
  const sig = req.headers.get("X-Signature-Ed25519");
  const ts = req.headers.get("X-Signature-Timestamp");
  if (!sig || !ts || !/^[0-9a-f]{128}$/i.test(sig)) return false;
  try {
    const key = await crypto.subtle.importKey("raw", hex(publicKey), { name: "Ed25519" }, false, ["verify"]);
    return await crypto.subtle.verify("Ed25519", key, hex(sig), enc.encode(ts + body));
  } catch {
    return false;
  }
}

// Monday 00:00 Manila (as UTC ms) for any instant; 1970-01-01 was a Thursday.
export function weekStart(ms) {
  const d = Math.floor((ms + MNL) / DAY);
  return (d - ((d + 3) % 7)) * DAY - MNL;
}

// Open = the current week, or last week until its appeal window closes (Tue 00:00 Manila).
export function isOpenWeek(posted, now, appealDays = 1) {
  const wk = weekStart(posted);
  return wk <= now && now < wk + WEEK + appealDays * DAY;
}

export function tweetTime(id) {
  return Number((BigInt(id) >> 22n) + X_EPOCH);
}

export function parseTweetUrl(url) {
  const m = /(?:x|twitter)\.com\/([A-Za-z0-9_]{1,15})\/status(?:es)?\/(\d+)/.exec(url || "");
  return m ? { handle: m[1].toLowerCase(), id: m[2] } : null;
}

function manilaDate(ms) {
  const d = new Date(ms + MNL);
  return `${MONTHS[d.getUTCMonth()]} ${d.getUTCDate()}`;
}

const option = (i, name) => i.data?.options?.find((o) => o.name === name)?.value;

// Fast checks 1–4 for /submit. Returns { error } or { payload } for the workflow.
export function checkSubmit(i, members, now, appealDays) {
  const uid = i.member?.user?.id ?? i.user?.id;
  const url = String(option(i, "url") ?? "").trim();
  const t = parseTweetUrl(url);
  if (!t) return { error: "That isn't a tweet link." };
  if (!members[uid]) return { error: "You're not in the pact." };
  if (t.handle !== members[uid].replace(/^@/, "").toLowerCase())
    return { error: "That tweet isn't from your account." };
  const posted = tweetTime(t.id);
  if (!isOpenWeek(posted, now, appealDays))
    return { error: `That tweet is from ${manilaDate(posted)}; that week is closed.` };
  return { payload: { action: "submit", url, tweet_id: t.id, discord_id: uid } };
}

export function checkVouch(i, members) {
  const uid = i.member?.user?.id ?? i.user?.id;
  const target = String(option(i, "member") ?? "");
  if (!members[uid]) return { error: "You're not in the pact." };
  if (!members[target]) return { error: "That person isn't in the pact." };
  if (target === uid) return { error: "You can't vouch for yourself." };
  return { payload: { action: "vouch", discord_id: uid, target_id: target } };
}

const reply = (content) => Response.json({ type: 4, data: { content, flags: EPHEMERAL } });

async function dispatch(env, i, payload, fetchImpl) {
  const res = await fetchImpl(`https://api.github.com/repos/${env.GH_REPO}/dispatches`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${env.GH_TOKEN}`,
      Accept: "application/vnd.github+json",
      "User-Agent": "tweet-watcher",
    },
    body: JSON.stringify({ event_type: "verify-proof", client_payload: { ...payload, token: i.token } }),
  });
  if (res.ok) return;
  // Don't leave the member staring at "thinking..." for 15 minutes.
  await fetchImpl(`https://discord.com/api/v10/webhooks/${i.application_id}/${i.token}/messages/@original`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ content: `Couldn't start the check (GitHub ${res.status}). Try again in a minute.` }),
  });
}

export async function handle(req, env, ctx, { now = Date.now(), fetchImpl = fetch } = {}) {
  if (req.method !== "POST") return new Response("Tweet Watcher interactions endpoint", { status: 405 });
  const body = await req.text();
  if (!(await verifySig(req, body, env.DISCORD_PUBLIC_KEY))) return new Response("bad signature", { status: 401 });
  const i = JSON.parse(body);
  if (i.type === 1) return Response.json({ type: 1 }); // PING -> PONG
  if (i.type !== 2) return reply("Unsupported interaction.");

  const members = JSON.parse(env.MEMBERS); // {discord_id: x_handle}
  const appealDays = Number(env.APPEAL_DAYS ?? 1);
  const name = i.data?.name;
  const result =
    name === "submit" ? checkSubmit(i, members, now, appealDays)
    : name === "vouch" ? checkVouch(i, members)
    : { error: "Unknown command." };
  if (result.error) return reply(result.error);

  ctx.waitUntil(dispatch(env, i, result.payload, fetchImpl));
  return Response.json({ type: 5, data: { flags: EPHEMERAL } }); // deferred + ephemeral
}
