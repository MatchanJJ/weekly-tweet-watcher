from datetime import datetime, timedelta, timezone

import pytest

from src import state, verify_proof
from src.evaluate import COMPLIED, FLAGGED, VOUCH_PENDING
from src.manual import X_EPOCH_MS
from src.window import MNL

KEY = "2026-10-19"
MON = datetime(2026, 10, 26, 9, 12, tzinfo=MNL)      # appeal window for Oct 19–25
THU = datetime(2026, 10, 22, 20, 0, tzinfo=MNL)      # mid-week


def id_at(dt):
    return str((int(dt.timestamp() * 1000) - X_EPOCH_MS) << 22)


def link(handle, dt):
    return f"https://x.com/{handle}/status/{id_at(dt)}"


def lookup_ok(author=None, **flags):
    """A fake Sorsa lookup that returns the tweet as public."""
    def lookup(url, tweet_id):
        handle = url.split("/")[3]
        created = datetime.fromtimestamp(((int(tweet_id) >> 22) + X_EPOCH_MS) / 1000, tz=timezone.utc)
        return {"id": tweet_id, "url": url, "created_at": created, "author": author or handle,
                "is_retweet": flags.get("rt", False), "is_reply": flags.get("reply", False),
                "is_quote": False, "text": ""}
    return lookup


def lookup_none(url, tweet_id):
    return None


@pytest.fixture
def provisional(tmp_state, fake_discord):
    """The Monday scan has run and posted summary message 1 with everyone flagged."""
    state.save_scan(KEY, {"week_start": KEY, "phase": "provisional", "summary_message_id": "1",
                          "members": {h: {"status": FLAGGED, "tweets": []}
                                      for h in ("handle_mark", "handle_a", "handle_b")}})
    return fake_discord


def submit(members, url, discord_id="111", now=MON, lookup=lookup_ok()):
    return verify_proof.handle_submit({"url": url, "discord_id": discord_id}, members, now, lookup)


def vouch(members, voucher, target, now=MON):
    return verify_proof.handle_vouch({"discord_id": voucher, "target_id": target}, members, now)


def status(members, i):
    return state.views_for(KEY, members)[i]["status"]


def test_valid_link_verified_and_summary_edited(members, provisional):
    tweeted = datetime(2026, 10, 23, 18, tzinfo=MNL)
    reply = submit(members, link("handle_mark", tweeted))
    assert reply.startswith("Verified ✅ Counted for Oct 19 – Oct 25, 2026")
    assert status(members, 0) == COMPLIED
    assert provisional.edits[-1]["id"] == "1"
    assert "✅ Mark (@handle_mark) · 1 post (proof accepted)" in provisional.edits[-1]["content"]


def test_link_with_other_members_handle(members, provisional):
    assert submit(members, link("handle_a", THU)) == "That tweet isn't from your account."


def test_not_a_member_or_link(members, provisional):
    assert submit(members, "https://example.com") == "That isn't a tweet link."
    assert submit(members, link("handle_mark", THU), discord_id="999") == "You're not in the pact."


def test_own_handle_on_someone_elses_tweet(members, provisional):
    reply = submit(members, link("handle_mark", THU), lookup=lookup_ok(author="handle_a"))
    assert reply == "Author doesn't match your account."
    assert state.load_proofs(KEY) == []


def test_two_weeks_ago_is_closed(members, provisional):
    reply = submit(members, link("handle_mark", datetime(2026, 10, 8, 12, tzinfo=MNL)))
    assert reply == "That tweet is from Oct 8; that week is closed."


def test_last_week_after_appeal_is_closed(members, provisional):
    tue = datetime(2026, 10, 27, 0, 10, tzinfo=MNL)
    reply = submit(members, link("handle_mark", THU), now=tue)
    assert "that week is closed" in reply


def test_same_link_twice(members, provisional):
    url = link("handle_mark", THU)
    submit(members, url)
    assert submit(members, url) == "Already counted, you're covered."


def test_retweet_and_reply_rejected(members, provisional):
    assert submit(members, link("handle_mark", THU), lookup=lookup_ok(rt=True)) == "Retweets don't count."
    assert submit(members, link("handle_mark", THU + timedelta(seconds=1)),
                  lookup=lookup_ok(reply=True)) == "Replies don't count."


def test_created_at_must_match_id(members, provisional):
    def lying(url, tweet_id):
        t = lookup_ok()(url, tweet_id)
        t["created_at"] = datetime(2026, 10, 5, tzinfo=timezone.utc)
        return t
    assert submit(members, link("handle_mark", THU), lookup=lying) == "Posted outside the week."


def test_lookup_fails_then_vouches(members, provisional):
    reply = submit(members, link("handle_mark", THU), lookup=lookup_none)
    assert "needs 2 vouches" in reply
    assert status(members, 0) == VOUCH_PENDING
    assert "needs 2 vouches (0/2)" in provisional.edits[-1]["content"]

    assert vouch(members, "111", "111") == "You can't vouch for yourself."
    assert vouch(members, "222", "111") == "Vouch recorded for Mark (1/2)."
    assert vouch(members, "222", "111") == "You've already vouched for Mark."
    assert status(members, 0) == VOUCH_PENDING
    assert vouch(members, "333", "111").startswith("Vouch recorded. Mark is now complied (vouched)")
    assert status(members, 0) == COMPLIED
    assert "(vouched)" in provisional.edits[-1]["content"]


def test_vouch_with_nothing_pending(members, provisional):
    assert vouch(members, "222", "111") == "Mark has no proof waiting for vouches."
    assert vouch(members, "999", "111") == "You're not in the pact."


def test_two_members_submit_close_together(members, provisional):
    submit(members, link("handle_mark", THU), discord_id="111")
    submit(members, link("handle_a", THU + timedelta(seconds=30)), discord_id="222")
    last = provisional.edits[-1]["content"]
    assert "✅ Mark" in last and "✅ Friend A" in last


def test_thursday_submission_before_scan(members, tmp_state, fake_discord):
    reply = submit(members, link("handle_mark", THU - timedelta(hours=2)), now=THU)
    assert reply.endswith("Monday's summary will show you as complied.")
    assert fake_discord.edits == []
    assert status(members, 0) == COMPLIED


def test_final_week_rejects(members, provisional):
    s = state.load_scan(KEY)
    s["phase"] = "final"
    state.save_scan(KEY, s)
    assert submit(members, link("handle_mark", THU)) == "That week is closed."


def test_main_replies_privately_and_hides_token(members, provisional, monkeypatch, capsys):
    monkeypatch.setenv("PAYLOAD", '{"action": "vouch", "discord_id": "222", "target_id": "111", '
                                  '"token": "SECRET-TOKEN"}')
    monkeypatch.setenv("DISCORD_APP_ID", "app")
    assert verify_proof.main(now=MON) == 0
    assert provisional.replies == ["Mark has no proof waiting for vouches."]
    assert "SECRET-TOKEN" not in capsys.readouterr().out
