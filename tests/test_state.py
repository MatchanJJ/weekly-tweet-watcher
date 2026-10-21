from datetime import datetime

from src import state
from src.evaluate import COMPLIED, FLAGGED, MISSED, UNVERIFIED, VOUCH_PENDING
from src.window import MNL

KEY = "2026-10-19"
NOW = datetime(2026, 10, 26, 9, 12, tzinfo=MNL)


def scan(**members):
    return {"week_start": KEY, "phase": "provisional", "summary_message_id": "1",
            "members": {h: e for h, e in members.items()}}


def proof(handle, tid, by="lookup"):
    return {"tweet_id": tid, "url": f"https://x.com/{handle}/status/{tid}", "handle": handle,
            "verified_by": by, "at": NOW.isoformat()}


def vouch(target, voucher):
    return {"target": target, "voucher": voucher, "at": NOW.isoformat()}


def view(member, s=None, proofs=(), vouches=(), final=False):
    return state.member_view(member, s, list(proofs), list(vouches), final)


def test_scan_tweets_comply(members):
    s = scan(handle_mark={"status": COMPLIED, "tweets": [{"id": "1", "url": "u1"}]})
    v = view(members[0], s)
    assert v["status"] == COMPLIED and v["count"] == 1 and v["note"] == ""


def test_lookup_proof_overrides_flag(members):
    s = scan(handle_mark={"status": FLAGGED, "tweets": []})
    v = view(members[0], s, [proof("handle_mark", "5")])
    assert v["status"] == COMPLIED and v["note"] == "proof accepted"


def test_proof_before_scan_counts(members):
    assert view(members[0], None, [proof("handle_mark", "5")])["status"] == COMPLIED


def test_duplicate_of_scanned_tweet_not_double_counted(members):
    s = scan(handle_mark={"status": COMPLIED, "tweets": [{"id": "5", "url": "u"}]})
    assert view(members[0], s, [proof("handle_mark", "5")])["count"] == 1


def test_vouch_flow(members):
    pending = [proof("handle_mark", "5", VOUCH_PENDING)]
    assert view(members[0], None, pending)["status"] == VOUCH_PENDING
    one = view(members[0], None, pending, [vouch("handle_mark", "handle_a")])
    assert one["status"] == VOUCH_PENDING and "(1/2)" in one["note"]
    selfie = view(members[0], None, pending, [vouch("handle_mark", "handle_a"),
                                              vouch("handle_mark", "handle_mark")])
    assert selfie["status"] == VOUCH_PENDING
    two = view(members[0], None, pending, [vouch("handle_mark", "handle_a"),
                                           vouch("handle_mark", "handle_b")])
    assert two["status"] == COMPLIED and two["note"] == "vouched"


def test_final_turns_everything_else_into_missed(members):
    s = scan(handle_mark={"status": UNVERIFIED, "tweets": []},
             handle_a={"status": FLAGGED, "tweets": []})
    assert view(members[0], s, final=True)["status"] == MISSED
    assert view(members[1], s, final=True)["status"] == MISSED
    pending = [proof("handle_b", "7", VOUCH_PENDING)]
    assert view(members[2], s, pending, final=True)["status"] == MISSED


def test_only_final_writes_missed(members):
    s = scan(handle_a={"status": FLAGGED, "tweets": []})
    assert view(members[1], s)["status"] == FLAGGED


def test_render_summary(members):
    s = scan(handle_mark={"status": FLAGGED, "tweets": []},
             handle_a={"status": COMPLIED, "tweets": [{"id": "1", "url": "u1"}, {"id": "2", "url": "u2"}]},
             handle_b={"status": FLAGGED, "tweets": []})
    views = [view(members[0], s, [proof("handle_mark", "5")]), view(members[1], s), view(members[2], s)]
    text = state.render_summary(KEY, views, NOW)
    assert text.startswith("📊 Weekly X check · Oct 19 – Oct 25, 2026 (Manila)")
    assert "✅ Mark (@handle_mark) · 1 post (proof accepted)" in text
    assert "✅ Friend A (@handle_a) · 2 posts" in text
    assert "🚩 <@333> (@handle_b) · no posts found" in text
    assert text.endswith("Provisional · appeals close Tue 00:00 · updated Mon 09:12")
    assert state.summary_pings(views) == ["333"]
    closed = state.render_summary(KEY, views, NOW, closed=True)
    assert closed.endswith("Closed · see final verdict") and "<@" not in closed


def test_proof_mode_member_shows_awaiting(members):
    members[2]["verify_mode"] = "proof"
    s = scan(handle_b={"status": FLAGGED, "tweets": []})
    assert "📝 <@333> (@handle_b) · awaiting proof" in state.summary_line(view(members[2], s), ping=True)


def test_summary_fits_one_message_with_many_links(members):
    tweets = [{"id": str(i), "url": f"https://x.com/handle_a/status/{1980000000000000000 + i}"}
              for i in range(40)]
    s = scan(handle_a={"status": COMPLIED, "tweets": tweets})
    text = state.render_summary(KEY, [view(m, s) for m in members], NOW)
    assert len(text) < 2000 and "…and 36 more" in text


def test_render_verdict(members):
    s = scan(handle_a={"status": COMPLIED, "tweets": [{"id": "1", "url": "u1"}]})
    views = [view(members[0], s, [proof("handle_mark", "5")], final=True),
             view(members[1], s, final=True), view(members[2], s, final=True)]
    text = state.render_verdict(KEY, views)
    assert "✅ Mark · 1 post (proof accepted)" in text
    assert "✅ Friend A · 1 post" in text
    assert "❌ <@333> · missed → penalty" in text
    assert state.verdict_pings(views) == ["333"]


def test_files_round_trip(tmp_state):
    state.write_proof(KEY, proof("handle_mark", "5"))
    state.write_proof(KEY, proof("handle_a", "6"))
    state.write_vouch(KEY, vouch("handle_mark", "handle_a"))
    state.save_scan(KEY, scan())
    assert {p["tweet_id"] for p in state.load_proofs(KEY)} == {"5", "6"}
    assert state.load_vouches(KEY)[0]["voucher"] == "handle_a"
    assert state.load_scan(KEY)["week_start"] == KEY
    assert state.load_scan("2026-10-12") is None


def test_commit_skipped_outside_actions(tmp_state):
    assert state.commit_and_push([tmp_state / "x"], "msg") is False
