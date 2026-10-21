# Weekly Tweet Watcher — Plan v2: Proof Submission & Appeals

Oct 22, 2026 · @M

## What changes from v1

In v2, Monday's summary becomes **provisional** and a 24-hour appeal window opens. Any member flagged in the summary runs `/submit <x-url>` in Discord. The bot looks up that tweet directly, checks it, and edits the summary in place. The final verdict, and any penalties, post Tuesday at 00:05.

The point is that a direct tweet-URL lookup works even when timeline scraping misses an account, whether from a search ban or reduced visibility to logged-out viewers. Your account is the case in point: Sorsa and Apify both miss your recent posts, but both can confirm a specific tweet.

| Area | v1 | v2 |
| --- | --- | --- |
| Weekly summary | Final on posting | Provisional, edited live as proofs come in |
| No tweets found | Missed, penalty | Flagged, with 24 h to submit proof |
| Proof submission | Manual GitHub re-run with `EXTRA_LINKS` | `/submit` slash command in Discord |
| Verdict | Monday 00:05 | Tuesday 00:05, a separate final message |
| New components | none | Discord app (slash command), Cloudflare Worker, 2 new workflows, saved weekly state |
| Unchanged |  | Apify actor, week window, Monday scan, webhook posting |

Everything stays on free tiers. The only new cost is $0.005 per submitted proof on Apify.

## Weekly lifecycle

The week now ends in two steps. Monday's scan posts a provisional summary, and Tuesday's job posts the verdict. In between, a flagged member can still prove they posted.

&#91;embedded content: weekly lifecycle · 4 phases, 4 member statuses\]

Only the Tuesday job can turn "flagged" into "missed", so a scraper miss on Monday costs nobody a penalty.

## Submission options compared

The pick is **A, the `/submit` slash command**, with **D, peer vouching,** as the fallback for when a lookup itself fails. B is the simplest alternative if you'd rather not add Cloudflare.

| Option | How it works | Response time | Extra setup | Trade-off |
| --- | --- | --- | --- | --- |
| **A. `/submit` slash command** | Discord sends the command to a Cloudflare Worker, which starts a GitHub workflow that validates the link and edits the summary | About 1 min | Discord app, Worker, GitHub token | Best experience; one more free platform |
| B. Proof channel, polled | Members paste links in `#proof`. An hourly Monday workflow reads new messages with a bot token | Up to 1 h | Discord app with a bot token | No Worker, but slower and needs the Message Content intent |
| C. GitHub issue form | A member opens a "Submit proof" issue, which triggers the verify workflow | About 1 min | Every member needs repo access | Leaves Discord; awkward for a chat group |
| D. Peer vouch | The other 2 members open the submitted link and each run /vouch on the flagged member; 2 vouches confirm it | Instant | Same app as A | Human check, used only when the automated lookup fails |

**Why A over B:** members get an instant "checking..." reply and a result inside a minute, in the same channel. The Worker handles about 10 requests a week, against Cloudflare's free allowance of 100,000 a day.

## Architecture

The Worker is the only always-reachable piece, and its job is to answer Discord within 3 seconds and hand off. All real logic stays in the Python repo you already have from v1.

&#91;embedded content: /submit request path · 6 steps\]

The GitHub workflow runs steps 4 to 6. If the Apify lookup at step 4 can't see the tweet, the proof is saved as vouch-pending and the summary shows it waiting for 2 vouches.

## /submit command and validation

The command takes one argument, `/submit url:<x.com link>`. The week is worked out from the tweet itself, so a member can submit either during the week or during the appeal window.

**Request lifecycle,** following [Discord's interaction rules](https://discord.com/developers/docs/interactions/receiving-and-responding):

1. Discord POSTs the interaction to the Worker. The Worker verifies the Ed25519 signature from the `X-Signature-Ed25519` and `X-Signature-Timestamp` headers and answers `PING` with `PONG`.
2. The Worker runs the fast checks (table below). A failure gets an immediate ephemeral reply: type 4 with flag 64, visible only to the submitter.
3. If the checks pass, the Worker replies with type 5 (deferred, ephemeral), so the member sees "Tweet Watcher is thinking...". The initial response must reach Discord within 3 seconds.
4. The Worker starts the `verify-proof` workflow via GitHub `repository_dispatch`, passing the link, the member, and the interaction token.
5. The workflow does the deep checks, updates the weekly state, edits the public summary, and then sets the member's private reply with `PATCH /webhooks/{app_id}/{token}/messages/@original`. The interaction token is valid for 15 minutes, which comfortably covers a GitHub job that starts in under a minute.

**Validation rules:**

| # | Check | Where | Failure reply |
| --- | --- | --- | --- |
| 1 | Link matches `x.com` or `twitter.com/<handle>/status/<id>` | Worker | "That isn't a tweet link." |
| 2 | Submitter's Discord ID is in the member list | Worker | "You're not in the pact." |
| 3 | Handle in the link equals the submitter's handle (case-insensitive) | Worker | "That tweet isn't from your account." |
| 4 | Tweet ID decodes to an open week: the current week, or last week before Tue 00:05 | Worker | "That tweet is from Oct 5; that week is closed." |
| 5 | Tweet ID not already counted | Workflow | "Already counted, you're covered." |
| 6 | Tweet exists and is public, via Apify `tweetUrls` lookup ($0.005) | Workflow | Falls back to a peer vouch (see Safeguards) |
| 7 | Real author from the lookup equals the member's handle | Workflow | "Author doesn't match your account." |
| 8 | Not a retweet; replies follow the group rule | Workflow | "Retweets don't count." |
| 9 | `createdAt` is inside the week window, cross-checked with the ID date | Workflow | "Posted outside the week." |

Checks 1–4 cost nothing and take milliseconds, so typos and wrong links never reach Apify or GitHub. Check 3 alone can be faked by typing a different handle into the URL path, which is why check 7 confirms the author from the tweet itself.

## State and summary editing

Each week's result lives in one JSON file committed to the repo. Every workflow reads it, changes it, and re-renders the summary from it, so the Discord message always matches the file.

**File:** `state/<week-start>.json`, for example `state/2026-10-19.json`:

```json
{
  "week_start": "2026-10-19",
  "phase": "provisional",
  "summary_message_id": "1301234567890123456",
  "members": {
    "handle_mark": {
      "status": "complied",
      "tweets": [],
      "proofs": [{"tweet_id": "1980...", "url": "https://x.com/...", "verified_by": "lookup", "at": "2026-10-26T09:12:00+08:00"}],
      "vouches": []
    },
    "handle_a": {"status": "complied", "tweets": ["1979..."], "proofs": [], "vouches": []},
    "handle_b": {"status": "flagged", "tweets": [], "proofs": [], "vouches": []}
  }
}
```

**Statuses:** `complied`, `flagged` (no tweets found yet), `unverified` (scan failed), `vouch_pending`, `missed` (final phase only) and `excused` (phase 2 extra).

**Writes:**

- `weekly-check` creates the file and posts the summary with `?wait=true`, which returns the message ID that gets stored
- `verify-proof` writes each accepted proof or vouch as its own file, `state/2026-10-19/proofs/<tweet_id>.json`. Two proofs arriving together never edit the same file, and they're merged into the member's `proofs` list when rendering
- `finalize` sets `phase: final` and converts any remaining `flagged` or `unverified` to `missed`
- The summary is always re-rendered after `git pull`, from the scan file plus every proof file, so a concurrent proof can't be dropped. Pushes retry `git pull --rebase` up to 3 times
- Proofs sent before Monday's scan go into the current week's folder, and the scan picks them up
- Weekly commits by `github-actions[bot]` also keep the repo active

**Editing the summary:** `PATCH {DISCORD_WEBHOOK_URL}/messages/{summary_message_id}` with the fully re-rendered text. It uses the same secret as v1. The footer reads `Provisional · appeals close Tue 00:05 · updated 09:12`.

**Final verdict:** Tuesday 00:05 posts a **new** message, so everyone gets a notification, and marks the provisional summary `Closed · see final verdict`.

```text
🧾 Final verdict · Oct 19 – Oct 25
✅ Mark · 1 post (proof accepted)
✅ Friend A · 2 posts
❌ @Friend B · missed → penalty
```

## Code changes

v2 adds one small Cloudflare Worker in JavaScript, two Python entry points, two workflows, and a one-time command registration script. The v1 code stays, plus a shared `state.py`.

**Repo layout, new items only:**

```text
weekly-tweet-watcher/
├── worker/
│   ├── src/index.js           # Discord interactions endpoint
│   └── wrangler.toml
├── scripts/register_commands.py   # one-time: creates /submit in your server
├── src/
│   ├── state.py               # load, merge proofs, render summary
│   ├── verify_proof.py        # deep checks 5–9, write proof, edit messages
│   └── finalize.py            # Tuesday verdict
├── .github/workflows/
│   ├── verify-proof.yml       # on repository_dispatch
│   └── finalize.yml           # Tue 00:05 Manila
└── state/                     # written by workflows only
```

**Worker sketch** (`worker/src/index.js`, about 70 lines in total):

```js
const enc = new TextEncoder();
const hex = h => new Uint8Array(h.match(/../g).map(b => parseInt(b, 16)));
const MNL = 8 * 3600e3, DAY = 864e5, WEEK = 7 * DAY;

async function verifySig(req, body, env) {
  const sig = req.headers.get("X-Signature-Ed25519");
  const ts = req.headers.get("X-Signature-Timestamp");
  if (!sig || !ts) return false;
  const key = await crypto.subtle.importKey(
    "raw", hex(env.DISCORD_PUBLIC_KEY), { name: "Ed25519" }, false, ["verify"]);
  return crypto.subtle.verify("Ed25519", key, hex(sig), enc.encode(ts + body));
}

// Monday 00:00 Manila (UTC ms) for any instant; 1970-01-01 was a Thursday
function weekStart(ms) {
  const d = Math.floor((ms + MNL) / DAY);
  return (d - ((d + 3) % 7)) * DAY - MNL;
}
function isOpenWeek(posted, now = Date.now()) {
  const cur = weekStart(now), wk = weekStart(posted);
  return wk === cur || (wk === cur - WEEK && now < cur + DAY);   // appeal = Monday
}

const reply = content => Response.json({ type: 4, data: { content, flags: 64 } });

export default {
  async fetch(req, env, ctx) {
    const body = await req.text();
    if (!(await verifySig(req, body, env))) return new Response("bad signature", { status: 401 });
    const i = JSON.parse(body);
    if (i.type === 1) return Response.json({ type: 1 });             // PING -> PONG
    if (i.data?.name !== "submit") return reply("Unknown command.");

    const members = JSON.parse(env.MEMBERS);                       // {discord_id: x_handle}
    const uid = i.member?.user?.id ?? i.user?.id;
    const url = i.data.options?.find(o => o.name === "url")?.value ?? "";
    const m = url.match(/(?:x|twitter)\.com\/([^/?#]+)\/status\/(\d+)/);
    if (!m) return reply("That isn't a tweet link.");
    if (!members[uid]) return reply("You're not in the pact.");
    if (m[1].toLowerCase() !== members[uid].toLowerCase()) return reply("That tweet isn't from your account.");
    const posted = Number((BigInt(m[2]) >> 22n) + 1288834974657n);
    if (!isOpenWeek(posted)) return reply("That tweet is from a closed week.");

    ctx.waitUntil(fetch(`https://api.github.com/repos/${env.GH_REPO}/dispatches`, {
      method: "POST",
      headers: { Authorization: `Bearer ${env.GH_TOKEN}`, Accept: "application/vnd.github+json", "User-Agent": "tweet-watcher" },
      body: JSON.stringify({ event_type: "verify-proof",
        client_payload: { url, tweet_id: m[2], discord_id: uid, token: i.token } }),
    }));
    return Response.json({ type: 5, data: { flags: 64 } });          // deferred + ephemeral
  },
};
```

CPU work per request is one signature check plus a regex, far under the 10 ms free-plan limit; waiting on the GitHub call doesn't count toward CPU time.

**verify-proof.yml:**

```yaml
name: verify-proof
on:
  repository_dispatch:
    types: [verify-proof]
permissions:
  contents: write
jobs:
  verify:
    runs-on: ubuntu-latest
    timeout-minutes: 8
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: pip install -r requirements.txt
      - run: python -m src.verify_proof     # writes proof file, commits, re-renders, PATCHes
        env:
          PAYLOAD: ${{ toJson(github.event.client_payload) }}
          APIFY_TOKEN: ${{ secrets.APIFY_TOKEN }}
          DISCORD_WEBHOOK_URL: ${{ secrets.DISCORD_WEBHOOK_URL }}
          DISCORD_APP_ID: ${{ secrets.DISCORD_APP_ID }}
```

The script never prints `PAYLOAD`, because it holds the interaction token. `finalize.yml` matches `weekly-check.yml` with `cron: "5 0 * * 2"` and `timezone: "Asia/Manila"`, running `python -m src.finalize`.

**Apify call for a single proof:**

```python
run = client.actor("nick.cheng/x-twitter-profile-tweets-scraper").call(
    run_input={"tweetUrls": [url], "includeAuthorProfile": False}, timeout_secs=120)
row = next(client.dataset(run["defaultDatasetId"]).iterate_items(), None)
# row None or chargedForThis == False  ->  lookup failed  ->  vouch fallback
```

## Safeguards for search-banned accounts

The best fix is to make the Monday summary right the first time, so appeals become rare. These four additions do that, and the first two cost nothing to run.

1. **Submit during the week, not just after.** `/submit` accepts any tweet from the current week. The proof is saved straight away, the member gets "Saved for Oct 19–25", and Monday's summary already shows them as complied. For an account the scraper can't see, the habit becomes: post, then `/submit` the link.
2. **Per-member verify mode.** Add `"verify_mode": "proof"` to a member in `members.json`. The weekly scan skips that account, which saves $0.005, and the summary shows `awaiting proof` instead of `flagged`. A Sunday 18:00 nudge pings any proof-mode member with no proof yet.
3. **`/vouch` fallback.** If the Apify lookup can't see the tweet, the proof is stored as `vouch_pending`, and the summary shows the link with "needs 2 vouches". The other 2 members open it and each run `/vouch member:@Mark`. Two vouches set the status to `complied (vouched)`. The flagged member can't vouch for themselves.
4. **Check why the account is hidden.** The weekly actor reads the profile's Posts tab, not search, so missing posts there point to reduced visibility for logged-out viewers rather than a pure search ban. One setting worth checking in X's privacy settings is whether your posts are marked as containing sensitive media, since that hides content from logged-out visitors. Re-run the Apify test after any change; if your posts reappear, you can turn proof mode off.

All proofs, vouches and verdicts stay in `state/` as a permanent record, so penalty disputes can be checked against the commit history.

## Setup checklist

These steps come on top of the v1 checklist and take about 45 minutes. Most of the time goes on Discord app setup and the first Worker deploy.

- [ ] In the Discord Developer Portal, create a New Application named "Tweet Watcher" and copy its Application ID and Public Key
- [ ] On the Bot tab, generate a token. It's used only once, locally, by the registration script, so never commit it
- [ ] In the OAuth2 URL generator, select the `applications.commands` scope and open the link to add the app to your server
- [ ] Run `scripts/register_commands.py` to create `/submit` and `/vouch` as guild commands, which appear instantly
- [ ] Create a free Cloudflare account and deploy the Worker with `npx wrangler deploy`
- [ ] Set the Worker secrets with `wrangler secret put`: `DISCORD_PUBLIC_KEY`, `MEMBERS` (a Discord ID to handle map), `GH_REPO` and `GH_TOKEN`
- [ ] Create a GitHub fine-grained token for this repo only, with Contents set to read and write (needed for `repository_dispatch`) and a 1-year expiry. Set a calendar reminder to renew it
- [ ] In the Developer Portal under General Information, paste the Worker URL as the Interactions Endpoint URL. Discord sends a test PING and refuses to save if the signature check fails
- [ ] Add the `DISCORD_APP_ID` repo secret, and set Actions workflow permissions to read and write
- [ ] In `members.json`, set `verify_mode: "proof"` for any account the scan can't see

## Testing and milestones

The target is v2 live for the week of Oct 26 – Nov 1: a provisional summary on Monday, Nov 2, and the final verdict on Tuesday, Nov 3. v1 ships on Oct 26 as planned, with manual `EXTRA_LINKS` re-runs as the interim appeal.

**Test cases:**

| Case | Expected |
| --- | --- |
| Valid in-window link from own account | Private "verified" reply; summary edited within about 1 min |
| Link containing another member's handle | Rejected instantly by the Worker |
| Own handle typed into the URL of someone else's tweet | Rejected at check 7 (author mismatch) |
| Tweet from 2 weeks ago | "Closed week" |
| Same link submitted twice | "Already counted" |
| Submission for last week at Tue 00:10 | "Closed week" |
| Lookup can't see the tweet | `vouch_pending`; 2 vouches give complied; a self-vouch is rejected |
| 2 members submit in the same minute | Both appear in the summary |
| Request with no valid signature (curl to the Worker) | 401 |
| Submission on Thursday for the current week | Monday's summary already shows complied |
| `weekStart()` at Mon 00:00:00 and Sun 23:59:59 Manila | Correct week each time |

**Milestones:**

1. **Oct 26:** v1 goes live. Appeals use a manual re-run with `EXTRA_LINKS`.
2. **Oct 27–28:** Discord app and Worker skeleton. Gate: Discord accepts the Interactions Endpoint URL.
3. **Oct 29–31:** `/submit` working end to end with `verify-proof`, the state folder, and live summary edits.
4. **Nov 1:** `finalize`, `/vouch`, and proof mode, plus the test table above, run in a test channel.
5. **Nov 2–3:** first v2 week. Monday's provisional summary, then Tuesday's final verdict.

## Risks and open decisions

The new risks are about secrets and timing, not data. Each one has a cheap mitigation, and no failure can turn into a wrong penalty, because only `finalize` ever writes `missed`.

| Risk | Impact | Mitigation |
| --- | --- | --- |
| GitHub job starts more than 15 min late | The member's private reply expires | The summary edit still happens; the member checks the summary |
| `GH_TOKEN` in the Worker leaks | Someone could trigger workflows or push to the repo | Fine-grained token, this repo only, Contents scope only, 1-year expiry |
| Interaction token printed in logs | Anyone reading the logs could reply as the bot for 15 min | Never print `PAYLOAD`; the repo stays private |
| The single-tweet lookup is also blocked for a restricted account | The proof can't be auto-verified | `/vouch` fallback; proof mode for that member |
| A member deletes a tweet after it's verified | Gaming the pact | The proof is stored with a timestamp; the group decides the rule |
| Discord changes its interaction API | `/submit` breaks | v1's manual `EXTRA_LINKS` re-run still works as a backup path |

**Open decisions for the group:**

- [ ] Appeal window: Monday only (24 h, the default) or through Tuesday (48 h)?
- [ ] With 3 members and no self-vouching, is the default of 2 vouches right, or should 1 be enough?
- [ ] Does a tweet deleted after verification still count?
- [ ] Should the final verdict state the penalty itself?
- [ ] Carried over from v1: do replies count as a weekly post?
