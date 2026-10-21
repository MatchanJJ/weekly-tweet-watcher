"""Tuesday 00:05: post the final verdict and close the provisional summary.

This is the only place a member can become "missed".
"""
import os
import sys
from datetime import datetime

from . import discord, state
from .main import env_flag
from .window import MNL, judged_week


def main(now=None):
    now = now or datetime.now(MNL)
    dry_run = env_flag("DRY_RUN")
    webhook = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    if not webhook and not dry_run:
        print("DISCORD_WEBHOOK_URL is not set", file=sys.stderr)
        return 1

    try:
        start, _ = judged_week(now=now, week_start=os.environ.get("WEEK_START") or None)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    key = state.week_key(start)
    scan = state.load_scan(key)
    if scan is None:
        # Without a scan we can't tell a miss from a broken job, so judge nobody.
        print(f"No scan for week {key}; refusing to finalize. Re-run weekly-check first.",
              file=sys.stderr)
        return 1
    if scan.get("phase") == state.FINAL:
        print(f"Week {key} is already final.")
        return 0

    members = state.load_members()
    views = state.views_for(key, members, final=True, scan=scan)
    for v in views:
        print(f"  {v['member']['name']}: {v['status']} ({v['count']} posts) {v['note']}")
    verdict = state.render_verdict(key, views)
    if dry_run:
        discord.post_message(webhook, verdict, state.verdict_pings(views), dry_run=True)
        return 0

    try:
        scan["final_message_id"] = discord.post_message(webhook, verdict, state.verdict_pings(views))
    except Exception as exc:
        print(f"Posting the verdict failed: {exc}", file=sys.stderr)
        return 1
    scan["phase"] = state.FINAL
    scan["finalized_at"] = now.isoformat()
    scan["verdict"] = {v["handle"]: {"status": v["status"], "posts": v["count"], "note": v["note"]}
                       for v in views}
    path = state.save_scan(key, scan)
    try:
        state.refresh_summary(key, members, now, webhook)   # footer → "Closed · see final verdict"
    except Exception as exc:
        print(f"Couldn't close the provisional summary: {exc}", file=sys.stderr)
    state.commit_and_push([path], f"final verdict: week of {key}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
