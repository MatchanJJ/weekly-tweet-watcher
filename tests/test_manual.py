from datetime import datetime, timezone

from src.manual import X_EPOCH_MS, manual_proofs, parse_link, split_links, tweet_time


def id_at(dt):
    return (int(dt.timestamp() * 1000) - X_EPOCH_MS) << 22


NOW = datetime(2026, 10, 19, 1, tzinfo=timezone.utc)


def test_known_id_decodes():
    # Snowflake 1585841080431321088 was minted on 2022-10-28.
    assert tweet_time(1585841080431321088).date().isoformat() == "2022-10-28"


def test_id_round_trip():
    dt = datetime(2026, 10, 14, 3, 4, 5, tzinfo=timezone.utc)
    assert tweet_time(id_at(dt)) == dt


def test_parse_link_variants():
    tid = id_at(datetime(2026, 10, 14, tzinfo=timezone.utc))
    for url in (f"https://x.com/Handle_A/status/{tid}",
                f"https://twitter.com/handle_a/status/{tid}?s=20",
                f"mobile.twitter.com/handle_a/status/{tid}"):
        handle, got_id, _ = parse_link(url)
        assert handle == "handle_a" and got_id == str(tid)
    assert parse_link("https://example.com/foo") is None
    assert parse_link(None) is None


def test_in_window_link_becomes_manual_proof(members, week):
    tid = id_at(datetime(2026, 10, 14, tzinfo=timezone.utc))
    proofs, rejected = manual_proofs(members, [f"https://x.com/Handle_B/status/{tid}"], *week, NOW)
    assert rejected == []
    assert proofs[0]["handle"] == "handle_b" and proofs[0]["verified_by"] == "manual"
    assert proofs[0]["url"] == f"https://x.com/handle_b/status/{tid}"


def test_wrong_week_and_unknown_handle_rejected(members, week):
    old = id_at(datetime(2026, 10, 5, tzinfo=timezone.utc))
    good = id_at(datetime(2026, 10, 14, tzinfo=timezone.utc))
    proofs, rejected = manual_proofs(members, [f"https://x.com/handle_b/status/{old}",
                                               f"https://x.com/stranger/status/{good}",
                                               "not-a-link"], *week, NOW)
    assert proofs == []
    assert [reason for _, reason in rejected] == [
        "posted outside the judged week", "@stranger is not a member", "not a tweet link"]


def test_split_links():
    assert split_links("a b,c\nd") == ["a", "b", "c", "d"]
    assert split_links(None) == []
