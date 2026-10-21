# Weekly Tweet Watcher — Implementation Plan

Oct 21, 2026 · @M

## Overview

Once a week, a scheduled job scrapes each member's X posts from the past Monday to Sunday (Manila time) through Apify. It then posts a compliance summary to the group's Discord channel. Nobody has to submit anything by hand.

**The pact:** each of the 3 members posts at least once a week on X about their tech journey. Missing a week triggers the group's agreed penalty.

**Week window:** Monday 00:00:00 to Sunday 23:59:59, `Asia/Manila` (UTC+8).

**Bot output, once a week:**

- Per member: the tweet links they posted in the window, or a missed-week flag
- An "unverified" status when scraping fails for someone, so a scraper error never triggers a penalty
- An optional Saturday-evening reminder for anyone still at zero (phase 3)

## Architecture

Everything runs in one short GitHub Actions job. The only outside calls are the Apify actor and the Discord webhook.

&#91;embedded content: weekly job flow · 5 steps, 2 side inputs\]

Manual links, from a re-run, feed the same evaluation step, so a member can clear an "unverified" status without any code changes.

## Apify actor selection

Use [nick.cheng/x-twitter-profile-tweets-scraper](https://apify.com/nick.cheng/x-twitter-profile-tweets-scraper) as the primary actor. It scrapes timelines by handle, filters by `since`/`until`, needs no login, and gives free-plan runs the same data as paid plans. That last point rules out the popular alternatives: [apidojo/tweet-scraper](https://apify.com/apidojo/tweet-scraper) caps free accounts at 10 tweets per run, and apidojo's Unlimited actor runs free users in demo mode only.

| Item | Value |
| --- | --- |
| Price | $0.005 per account + $0.0003 per tweet |
| Weekly cost (3 accounts, \~10 tweets) | \~$0.018 |
| Monthly cost | \~$0.08, against Apify's $5 free monthly credit |
| Failures | Protected, suspended or misspelled accounts return an explanatory row and cost nothing |
| Key limit | Without login cookies, X shows only each account's latest few original posts |

**Input sent each week** (window converted to UTC):

```json
{
  "twitterHandles": ["handle_mark", "handle_a", "handle_b"],
  "since": "2026-10-11T16:00:00Z",
  "until": "2026-10-18T15:59:59Z",
  "maxTweetsPerProfile": 20,
  "includeRetweets": false,
  "includeReplies": false,
  "includeAuthorProfile": false
}
```

**Output fields used:** `itemType`, `id`, `url`, `createdAt` (ISO UTC), `authorUserName`, `isRetweet`, `isQuote`, `isReply`, `text`, plus the profile row's error and `chargedForThis` flags.

**Why the "latest few posts" limit is acceptable:** the pact only needs proof of one post per week. Timelines come from the Posts tab, which holds original posts only, so replies don't push weekly posts out of view. Do not add login cookies; the actor warns that X may lock accounts that read heavily.

**Fallback:** if the primary run fails, retry once, then mark affected members "unverified" (see Core logic). A second actor is a phase 3 option, not a launch requirement, because cheap search-based actors on the free plan cap results or pad them with mock rows.

## Project structure

The project is one small Python repo with no server and no database. Members live in a JSON file, and the two secrets live in GitHub.

```text
weekly-tweet-watcher/
├── .github/workflows/weekly-check.yml   # schedule + manual trigger
├── src/
│   ├── main.py        # entry: window → fetch → evaluate → post
│   ├── window.py      # Manila Mon–Sun bounds, UTC conversion
│   ├── fetcher.py     # Apify call, retry, normalise rows
│   ├── evaluate.py    # per-member status + qualifying tweets
│   ├── manual.py      # verify manually supplied tweet links
│   └── discord.py     # webhook POST, message formatting
├── tests/             # unit tests with saved Apify JSON fixtures
├── members.json
├── requirements.txt   # apify-client, requests, pytest
└── README.md
```

**members.json**

```json
[
  {"name": "Mark",     "x_handle": "handle_mark", "discord_id": "123456789012345678"},
  {"name": "Friend A", "x_handle": "handle_a",    "discord_id": "234567890123456789"},
  {"name": "Friend B", "x_handle": "handle_b",    "discord_id": "345678901234567890"}
]
```

`discord_id` is optional. It lets the summary ping a member who missed the week.

| Secret / variable | Where | Purpose |
| --- | --- | --- |
| `APIFY_TOKEN` | Repo secret | Calls the actor |
| `DISCORD_WEBHOOK_URL` | Repo secret | Posts to the group channel |
| `DRY_RUN` | Workflow input | Prints the message instead of posting it |
| `WEEK_START` | Workflow input | Re-check a past week (`YYYY-MM-DD`, a Monday) |
| `EXTRA_LINKS` | Workflow input | Tweet URLs to verify by hand when a member is unverified |

## Core logic

Each run judges one fixed week and gives every member exactly one of three statuses. A scraping problem can only produce "unverified", never "missed".

**1. Compute the week window** (`window.py`). The job runs Monday 00:05 Manila and judges the week that just ended. `WEEK_START` overrides this for re-checks.

```python
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

MNL = ZoneInfo("Asia/Manila")

def judged_week(now=None, week_start=None):
    if week_start:                                   # "YYYY-MM-DD" Monday
        start = datetime.fromisoformat(week_start).replace(tzinfo=MNL)
    else:
        now = now or datetime.now(MNL)
        this_monday = (now - timedelta(days=now.weekday())).replace(
            hour=0, minute=0, second=0, microsecond=0)
        start = this_monday - timedelta(days=7)
    end = start + timedelta(days=7)                  # exclusive
    return start, end

def to_utc_iso(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
```

**2. Fetch** (`fetcher.py`). Make one actor call for all three handles, with `since`/`until` from step 1 and `until` = end − 1 second. On an exception or timeout, retry once after 60 seconds. Split the dataset rows by `itemType` into tweets and profile rows.

**3. Filter locally.** Don't rely only on the actor's filter. A tweet qualifies when all of these hold:

- `authorUserName` matches the member's handle (case-insensitive)
- `start <= createdAt < end`
- `isRetweet` is false
- Replies are excluded by default (see the open question in Risks)

**4. Assign a status** (`evaluate.py`):

| Status | Rule | Penalty |
| --- | --- | --- |
| Complied | 1 or more qualifying tweets | No |
| Missed | Profile row returned OK, 0 qualifying tweets | Yes |
| Unverified | Run failed after retry, profile row has an error, or the account is protected | On hold until resolved |

**5. Manual override** (`manual.py`). When someone is unverified, anyone re-runs the workflow with `EXTRA_LINKS`. Each link is checked for free, with no API call:

```python
import re
X_EPOCH_MS = 1288834974657

def parse_link(url):
    m = re.search(r"(?:x|twitter)\.com/([^/]+)/status/(\d+)", url)
    handle, tweet_id = m.group(1), int(m.group(2))
    posted = datetime.fromtimestamp(
        ((tweet_id >> 22) + X_EPOCH_MS) / 1000, tz=timezone.utc)
    return handle, posted
```

The handle must match a member and `posted` must fall in the window. For a stronger check, pass the links to the actor's `tweetUrls` input, at $0.005 per tweet, to confirm the tweet exists.

**6. Build and post** the summary (see Discord message). Exit non-zero if posting fails, so GitHub emails the repo owner.

## Discord message

The bot posts through a channel webhook. It never reads the channel, so it needs no bot account, no token, and no always-on process.

**Create the webhook:** in Server Settings, open Integrations, then Webhooks, then New Webhook. Pick the group channel, name it "Tweet Watcher", and copy the URL into the `DISCORD_WEBHOOK_URL` secret.

**Sample summary:**

```text
📊 Weekly X check · Oct 12 – Oct 18, 2026 (Manila)

✅ Mark (@handle_mark) · 2 posts
   https://x.com/handle_mark/status/1977…
   https://x.com/handle_mark/status/1978…
✅ Friend A (@handle_a) · 1 post
   https://x.com/handle_a/status/1979…
❌ @Friend B (@handle_b) · no post this week → penalty

2/3 complied.
```

If a member is unverified, their line reads `⚠️ Friend B (@handle_b) · couldn't verify, re-run with your link`.

**Payload rules** (`discord.py`):

- Send `flags: 4` (suppress embeds), so a dozen X link previews don't flood the channel
- Ping only members who missed, using `<@discord_id>` plus `allowed_mentions: {"users": [...]}`
- Split at 2,000 characters, Discord's content limit, sending one message per chunk
- In `DRY_RUN`, print the payload to the Actions log instead of posting

## Deployment

GitHub Actions runs the job every Monday at 00:05 Manila time, using its native time-zone support. A manual "Run workflow" button covers dry runs, re-checks and manual links. [GitHub's schedule docs](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule) confirm the `timezone` key for cron entries.

```yaml
name: weekly-tweet-check

on:
  schedule:
    - cron: "5 0 * * 1"          # Monday 00:05
      timezone: "Asia/Manila"
  workflow_dispatch:
    inputs:
      dry_run:
        type: boolean
        default: true
      week_start:
        description: "Monday to judge, YYYY-MM-DD (blank = last week)"
        required: false
      extra_links:
        description: "Tweet URLs to verify manually, space-separated"
        required: false

concurrency: weekly-tweet-check

jobs:
  check:
    runs-on: ubuntu-latest
    timeout-minutes: 10
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: pip install -r requirements.txt
      - run: python -m src.main
        env:
          APIFY_TOKEN: ${{ secrets.APIFY_TOKEN }}
          DISCORD_WEBHOOK_URL: ${{ secrets.DISCORD_WEBHOOK_URL }}
          DRY_RUN: ${{ github.event_name == 'workflow_dispatch' && inputs.dry_run || 'false' }}
          WEEK_START: ${{ inputs.week_start }}
          EXTRA_LINKS: ${{ inputs.extra_links }}
```

**Why Monday 00:05 and not Sunday 23:59:** a post at 23:58 still counts, and the job runs after the week has fully closed. GitHub also warns that scheduled runs can be delayed under load, especially at the top of the hour. Because the window is computed from the date, a late start never changes the result.

**Keep the repo private.** In a public repo, GitHub automatically disables scheduled workflows after 60 days with no repository activity. A weekly job that never commits would hit that limit. Each run takes about a minute, well inside the free private-repo allowance.

## Setup checklist

Setup takes about 30 minutes, and only one member needs to do it.

- [ ] Create a free Apify account. Copy the API token from Settings, then API & Integrations
- [ ] Open the actor in Apify Console and do one test run with all three handles and a `since` date about 14 days back. Confirm that every account, including Mark's, returns recent posts
- [ ] Create a private GitHub repo called `weekly-tweet-watcher`
- [ ] Create the Discord webhook in the group channel
- [ ] Add the `APIFY_TOKEN` and `DISCORD_WEBHOOK_URL` repo secrets (Settings, then Secrets and variables, then Actions)
- [ ] Fill in `members.json` with names, X handles, and Discord user IDs (turn on Developer Mode, then right-click a user and choose Copy User ID)
- [ ] Push the code and the workflow to the default branch, since schedules only run from there
- [ ] Trigger a manual run with `dry_run` on and read the message in the Actions log
- [ ] Trigger a manual run with `dry_run` off and confirm the message lands in Discord
- [ ] Add `maxItems: 60` to the actor input as a per-run spend cap. On the free plan, runs stop when the $5 credit is used, so nothing is billed beyond it

## Testing plan

The evaluation logic is unit-tested offline against saved actor output, and the full pipeline is proven with dry runs before the first live Monday.

**Unit tests** (`pytest`, no network): save one real actor dataset as `tests/fixtures/run_ok.json`, then cover these cases.

| Case | Input | Expected |
| --- | --- | --- |
| Normal week | Each member has 1 or more tweets in the window | All complied |
| Missed week | One member's tweets are all before `start` | That member missed |
| Boundary, start | Tweet at Mon 00:00:00 Manila | Counts |
| Boundary, end | Tweet at Mon 00:00:00 of the next week | Does not count |
| Retweet only | Member's only post is a retweet | Missed |
| Pinned old tweet | Pinned post from May 2025, nothing new | Missed, not complied |
| Actor failure | Fetcher raises twice | All unverified, no penalty |
| Protected account | Profile row with error flag | That member unverified |
| Manual link | `EXTRA_LINKS` with an in-window ID | Unverified becomes complied |
| Wrong-week link | Link whose ID decodes to an earlier week | Rejected |
| Long message | 30 links | Split into chunks under 2,000 characters |

**Live checks:**

1. Do a dry run for last week (`week_start` = the previous Monday) and compare the result with what everyone actually posted.
2. Check Mark's account specifically. It broke Sorsa, so confirm a September or October post appears.
3. Do one real post to Discord, on a weekday, labelled as a test.
4. Watch the first scheduled Monday run in the Actions tab.

## Milestones

The target is a first live summary on Monday, Oct 26, judging the week of Oct 19–25. The phases run in order, and each one gates the next.

1. **Validate the data source, Oct 21–22.** Do a manual actor run in Apify Console for all 3 handles. Gate: Mark's recent posts show up.
2. **Build the core, Oct 22–23.** Write `window.py`, `fetcher.py`, `evaluate.py`, `discord.py` and `main.py`, plus the unit tests from the Testing plan.
3. **Wire up deployment, Oct 24.** Set up the repo, secrets, webhook and workflow, then do dry runs for the previous week. Gate: the dry-run output matches reality.
4. **Go live, Oct 26 at 00:05.** The first scheduled run posts to Discord, and the group reviews the result.
5. **Phase 2 extras, November.** These are optional:
   - A Saturday 18:00 reminder that runs the same fetch for Monday to now and pings anyone still at zero
   - A penalty ledger: append each week's result to `history.csv` and commit it, which also keeps the repo active
   - Monthly stats in the summary: streaks and total posts per member
   - A second actor as a fallback, if the primary breaks

## Risks and open decisions

The main risk is that X changes its site and breaks the scraper. The design limits the damage: a failure shows up as "unverified", and anyone can fix their own week with a manual link.

| Risk | Impact | Mitigation |
| --- | --- | --- |
| X changes its web app (the actor's README says X rebuilt it in October 2026) | Actor returns nothing or errors | Unverified status, manual links, a second actor in phase 2 |
| Actor is a small community project | Could be abandoned | Fetching sits behind `fetcher.py`, so swapping providers touches one file |
| Logged-out view shows only the latest few posts | A heavy poster's older links are missing | Only one post is needed to comply; the summary may list fewer links |
| GitHub schedule delay | Message arrives late | The window is date-based, so results are unaffected |
| Apify free credit changes | Runs stop | Usage is \~$0.08/month, so any paid fallback stays cheap |
| A member changes their X handle | Wrongly marked missed | The profile row errors, giving unverified, then update `members.json` |

**Open decisions for the group:**

- [ ] Do replies count as a weekly post? The default is no, so only original posts and quotes count
- [ ] Do quote tweets count? The default is yes
- [ ] What is the penalty, and should the bot state it in the message?
- [ ] Should a member be able to pause the pact, for example during exam week?
