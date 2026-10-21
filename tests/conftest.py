import json
from pathlib import Path

import pytest

from src import discord, state
from src.window import judged_week

FIXTURES = Path(__file__).parent / "fixtures"

MEMBERS = [
    {"name": "Mark", "x_handle": "handle_mark", "discord_id": "111"},
    {"name": "Friend A", "x_handle": "handle_a", "discord_id": "222"},
    {"name": "Friend B", "x_handle": "handle_b", "discord_id": "333"},
]


@pytest.fixture
def members():
    return [dict(m) for m in MEMBERS]


@pytest.fixture
def week():
    return judged_week(week_start="2026-10-12")


@pytest.fixture
def rows():
    return json.loads((FIXTURES / "run_ok.json").read_text(encoding="utf-8"))


@pytest.fixture
def tmp_state(tmp_path, monkeypatch, members):
    """Point state/ and members.json at a temp dir; never commit from tests."""
    monkeypatch.setattr(state, "STATE_DIR", tmp_path / "state")
    members_file = tmp_path / "members.json"
    members_file.write_text(json.dumps(members), encoding="utf-8")
    monkeypatch.setattr(state, "MEMBERS_FILE", members_file)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://discord.test/hook")
    return tmp_path


class FakeDiscord:
    def __init__(self):
        self.posts, self.edits, self.replies = [], [], []
        self._next = 9000

    def post_message(self, webhook, content, users=(), dry_run=False, session=None):
        self.posts.append({"content": content, "users": list(users), "dry_run": dry_run})
        if dry_run:
            return None
        self._next += 1
        return str(self._next)

    def edit_message(self, webhook, message_id, content, users=(), session=None):
        self.edits.append({"id": message_id, "content": content, "users": list(users)})

    def edit_interaction_reply(self, app_id, token, content, session=None):
        self.replies.append(content)


@pytest.fixture
def fake_discord(monkeypatch):
    fake = FakeDiscord()
    for name in ("post_message", "edit_message", "edit_interaction_reply"):
        monkeypatch.setattr(discord, name, getattr(fake, name))
    return fake
