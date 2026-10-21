"""One-time: create /submit and /vouch as guild commands (they appear instantly).

    $env:DISCORD_APP_ID = "..."; $env:DISCORD_BOT_TOKEN = "..."; $env:DISCORD_GUILD_ID = "..."
    python scripts/register_commands.py

    python scripts/register_commands.py --members   # print the Worker's MEMBERS secret

The bot token is only needed here, locally. Never commit it.
"""
import json
import os
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
STRING, USER = 3, 6

COMMANDS = [
    {"name": "submit", "description": "Submit a tweet as proof for the weekly X check",
     "options": [{"type": STRING, "name": "url", "description": "Link to your tweet (x.com/…/status/…)",
                  "required": True}]},
    {"name": "vouch", "description": "Vouch that a member's pending proof tweet is real",
     "options": [{"type": USER, "name": "member", "description": "Member whose tweet you opened",
                  "required": True}]},
]


def members_secret():
    members = json.loads((ROOT / "members.json").read_text(encoding="utf-8"))
    return json.dumps({m["discord_id"]: m["x_handle"].lstrip("@") for m in members if m.get("discord_id")})


def main(argv):
    if "--members" in argv:
        print(members_secret())
        return 0
    try:
        app_id = os.environ["DISCORD_APP_ID"]
        token = os.environ["DISCORD_BOT_TOKEN"]
        guild_id = os.environ["DISCORD_GUILD_ID"]
    except KeyError as missing:
        print(f"Set {missing.args[0]} first (see the docstring).", file=sys.stderr)
        return 1
    resp = requests.put(
        f"https://discord.com/api/v10/applications/{app_id}/guilds/{guild_id}/commands",
        headers={"Authorization": f"Bot {token}"}, json=COMMANDS, timeout=30)
    if not resp.ok:
        print(f"Discord returned {resp.status_code}: {resp.text}", file=sys.stderr)
        return 1
    print("Registered:", ", ".join(f"/{c['name']}" for c in resp.json()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
