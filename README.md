# Weekly Tweet Watcher

A weekly accountability check: each member posts on X at least once per Monday–Sunday (Manila time).

## How a week works

| When (Manila) | What happens |
| --- | --- |
| During the week | Optional: post, then `/submit url:<link>` in Discord. The bot replies "Saved for …" |
| Sun 18:00 | Members in proof mode with no proof yet get pinged |
| **Mon 00:05** | The scan scrapes everyone's posts and posts a **provisional** summary |
| Mon, all day | Anyone flagged runs `/submit`. The summary edits itself within about a minute |
| **Tue 00:05** | The **final verdict** posts as a new message. Only this step marks anyone as missed |

Statuses: ✅ complied · 🚩 flagged (no posts found yet) · ⚠️ unverified (scan failed) · ⏳ needs vouches · 📝 awaiting proof (proof mode) · ❌ missed (final verdict only)

If the bot can't see a submitted tweet, the proof waits for **2 vouches**. The other members open the link and run `/vouch member:@name`. Nobody can vouch for themselves.

Every scan, proof, vouch and verdict is committed under `state/` as a permanent record.

## Setup

### v1 (scan + Discord summary)
1. Create a [Sorsa](https://api.sorsa.io) account and copy the API key. A scan uses about one or two requests per scanned member. `/submit` checks links through X's free embed endpoint and only falls back to Sorsa if X won't show the tweet.
2. Create a Discord webhook in the group channel (Server Settings → Integrations → Webhooks).
3. Push to a **private** GitHub repo. Add the `SORSA_API_KEY` and `DISCORD_WEBHOOK_URL` repo secrets.
4. Go to Settings → Actions → General → Workflow permissions and choose **Read and write**, so the workflows can commit `state/`.
5. Fill in `members.json`. For any account the scraper can't see, add `"verify_mode": "proof"`. For someone who sometimes blogs instead, add `"blog": "https://their.site"`: if the scan finds no tweet, a blog post dated that week counts. This reads the post list from the site's script, so it currently only works for chicocaine.dev's layout ([src/blog.py](src/blog.py)).

### v2 (`/submit` and `/vouch`)
1. In the [Developer Portal](https://discord.com/developers/applications), create an application called **Tweet Watcher**. Copy its **Application ID** and **Public Key**.
2. On the Bot tab, reset the token and copy it. You only use it locally, in step 4.
3. In OAuth2 → URL Generator, tick `applications.commands`, then open the link to add the app to your server.
4. Register the commands. Get the server ID by right-clicking the server and choosing Copy Server ID (this needs Developer Mode):
   ```powershell
   $env:DISCORD_APP_ID = "..."; $env:DISCORD_BOT_TOKEN = "..."; $env:DISCORD_GUILD_ID = "..."
   python scripts/register_commands.py
   ```
5. Create a GitHub **fine-grained token**: this repo only, **Contents: read and write**, 1-year expiry. Set a reminder to renew it.
6. Deploy the Worker (this needs a free Cloudflare account):
   ```powershell
   cd worker
   npx wrangler login
   npx wrangler deploy
   npx wrangler secret put DISCORD_PUBLIC_KEY
   npx wrangler secret put GH_REPO        # e.g. yourname/weekly-tweet-watcher
   npx wrangler secret put GH_TOKEN
   python ../scripts/register_commands.py --members   # copy the output, then:
   npx wrangler secret put MEMBERS
   ```
7. In the Developer Portal → General Information, paste the Worker URL as the **Interactions Endpoint URL**. Discord sends a test ping and only saves if the signature check passes.
8. Add the `DISCORD_APP_ID` repo secret.

If someone joins or changes their Discord ID or X handle, update `members.json` **and** re-run `wrangler secret put MEMBERS`.

## Manual runs

Go to Actions and pick a workflow, then **Run workflow**. `dry_run` is on by default and prints the message instead of posting.

- **weekly-tweet-check**: `week_start` re-scans a past week. `extra_links` accepts tweet URLs as proof without a lookup. Use this as a backup if `/submit` is down
- **finalize**: posts the verdict for a week whose scan has run
- **proof-nudge**: sends the Sunday reminder now

## Development

```powershell
pip install -r requirements.txt
python -m pytest            # Python: scan, proofs, vouches, verdict
cd worker; node --test      # Worker: signatures, fast checks, dispatch
```

Settings to change:
- `ALLOW_REPLIES` and `ALLOW_QUOTES` in `src/evaluate.py` control what counts as a post
- `VOUCHES_NEEDED` in `src/state.py` sets how many vouches a proof needs
- The appeal length is `APPEAL` in `src/window.py` **and** `APPEAL_DAYS` in `worker/wrangler.toml`. If you change it, move the finalize cron too
