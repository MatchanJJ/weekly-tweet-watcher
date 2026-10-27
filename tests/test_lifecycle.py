"""Monday scan → proofs → Tuesday verdict, plus the Sunday nudge."""
from datetime import datetime

import pytest

from src import finalize, main, nudge, state
from src.fetcher import FetchResult, normalise
from src.window import MNL

KEY = "2026-10-12"
SCAN_AT = datetime(2026, 10, 19, 0, 5, tzinfo=MNL)
FINAL_AT = datetime(2026, 10, 20, 0, 5, tzinfo=MNL)


@pytest.fixture
def env(tmp_state, fake_discord, monkeypatch):
    monkeypatch.setenv("SORSA_API_KEY", "fake")
    for name in ("DRY_RUN", "WEEK_START", "EXTRA_LINKS"):
        monkeypatch.delenv(name, raising=False)
    return fake_discord


def fixture_fetch(rows, calls):
    def fetch(handles, since, until):
        calls.append(handles)
        return FetchResult(True, *normalise(rows))
    return fetch


def test_scan_posts_provisional_and_saves_state(env, rows):
    calls = []
    assert main.main(now=SCAN_AT, fetch=fixture_fetch(rows, calls)) == 0
    assert calls == [["handle_mark", "handle_a", "handle_b"]]
    post = env.posts[0]
    assert "🚩 <@333> (@handle_b) · no posts found" in post["content"]
    assert post["users"] == ["333"]
    s = state.load_scan(KEY)
    assert s["phase"] == "provisional" and s["summary_message_id"] == "9001"
    assert s["members"]["handle_b"]["status"] == "flagged"
    assert [t["id"] for t in s["members"]["handle_mark"]["tweets"]] == ["1001", "1002"]


def test_proof_mode_member_not_scanned(env, rows, members, tmp_state):
    members[2]["verify_mode"] = "proof"
    (tmp_state / "members.json").write_text(__import__("json").dumps(members), encoding="utf-8")
    calls = []
    main.main(now=SCAN_AT, fetch=fixture_fetch(rows, calls))
    assert calls == [["handle_mark", "handle_a"]]
    assert "📝 <@333> (@handle_b) · awaiting proof" in env.posts[0]["content"]


def test_proof_submitted_during_week_shows_on_monday(env, rows):
    state.write_proof(KEY, {"tweet_id": "77", "url": "https://x.com/handle_b/status/77",
                            "handle": "handle_b", "verified_by": "lookup", "at": "x"})
    main.main(now=SCAN_AT, fetch=fixture_fetch(rows, []))
    assert "✅ Friend B (@handle_b) · 1 post (proof accepted)" in env.posts[0]["content"]
    assert env.posts[0]["users"] == []


def test_dry_run_writes_nothing(env, rows, monkeypatch):
    monkeypatch.setenv("DRY_RUN", "true")
    main.main(now=SCAN_AT, fetch=fixture_fetch(rows, []))
    assert env.posts[0]["dry_run"] is True
    assert state.load_scan(KEY) is None


def test_rescan_edits_instead_of_reposting(env, rows):
    main.main(now=SCAN_AT, fetch=fixture_fetch(rows, []))
    main.main(now=SCAN_AT, fetch=fixture_fetch(rows, []))
    assert len(env.posts) == 1
    assert env.edits[-1]["id"] == "9001"


def test_finalize_posts_verdict_and_closes_summary(env, rows):
    main.main(now=SCAN_AT, fetch=fixture_fetch(rows, []))
    assert finalize.main(now=FINAL_AT) == 0
    verdict = env.posts[-1]
    assert verdict["content"].startswith("🧾 Final verdict · Oct 12 – Oct 18, 2026")
    assert "❌ <@333> · missed → penalty" in verdict["content"]
    assert verdict["users"] == ["333"]
    assert env.edits[-1]["content"].endswith("Closed · see final verdict")
    s = state.load_scan(KEY)
    assert s["phase"] == "final" and s["verdict"]["handle_b"]["status"] == "missed"
    assert s["verdict"]["handle_mark"] == {"status": "complied", "posts": 2, "note": ""}
    # running it again does nothing
    assert finalize.main(now=FINAL_AT) == 0 and len(env.posts) == 2


def test_finalize_refuses_without_scan(env):
    assert finalize.main(now=FINAL_AT) == 1
    assert env.posts == []


def test_unverified_scan_becomes_missed_only_at_final(env):
    main.main(now=SCAN_AT, fetch=lambda *a: FetchResult(ok=False, error="boom"))
    assert "⚠️" in env.posts[0]["content"]
    finalize.main(now=FINAL_AT)
    assert env.posts[-1]["content"].count("missed → penalty") == 3


def test_nudge_pings_proof_mode_member_without_proof(env, members, tmp_state):
    members[2]["verify_mode"] = "proof"
    (tmp_state / "members.json").write_text(__import__("json").dumps(members), encoding="utf-8")
    sunday = datetime(2026, 10, 25, 18, tzinfo=MNL)
    nudge.main(now=sunday)
    assert env.posts[0]["users"] == ["333"] and "Oct 19 – Oct 25" in env.posts[0]["content"]
    state.write_proof("2026-10-19", {"tweet_id": "1", "url": "u", "handle": "handle_b",
                                     "verified_by": "lookup", "at": "x"})
    nudge.main(now=sunday)
    assert len(env.posts) == 1


def test_deleted_summary_is_reposted(env, rows, monkeypatch):
    from src import discord
    main.main(now=SCAN_AT, fetch=fixture_fetch(rows, []))

    def gone(*a, **k):
        raise discord.MessageNotFound("404")
    monkeypatch.setattr(discord, "edit_message", gone)
    assert main.main(now=SCAN_AT, fetch=fixture_fetch(rows, [])) == 0
    assert len(env.posts) == 2
    assert state.load_scan(KEY)["summary_message_id"] == "9002"
