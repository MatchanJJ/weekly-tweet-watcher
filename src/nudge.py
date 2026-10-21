"""Sunday 18:00: ping proof-mode members who haven't submitted proof this week."""
import os
import sys
from datetime import datetime

from . import discord, state
from .evaluate import COMPLIED
from .main import env_flag
from .window import MNL, WEEK, format_range, week_start_of


def main(now=None):
    now = now or datetime.now(MNL)
    dry_run = env_flag("DRY_RUN")
    webhook = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    start = week_start_of(now)
    key = state.week_key(start)
    members = [m for m in state.load_members() if m.get("verify_mode") == "proof"]
    views = state.views_for(key, members)
    waiting = [v for v in views if v["status"] != COMPLIED]
    if not waiting:
        print("Nobody to nudge.")
        return 0
    users = [v["member"]["discord_id"] for v in waiting if v["member"].get("discord_id")]
    who = ", ".join(f"<@{v['member']['discord_id']}>" if v["member"].get("discord_id")
                    else v["member"]["name"] for v in waiting)
    text = (f"⏰ {who}: no proof yet for {format_range(start, start + WEEK)}. "
            f"Post on X, then run `/submit url:<link>` so Monday's summary counts it.")
    discord.post_message(webhook, text, users, dry_run=dry_run or not webhook)
    return 0


if __name__ == "__main__":
    sys.exit(main())
