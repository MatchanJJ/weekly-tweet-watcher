from src.evaluate import COMPLIED, FLAGGED, UNVERIFIED, evaluate
from src.fetcher import FetchResult, normalise


def run(rows):
    tweets, profiles = normalise(rows)
    return FetchResult(ok=True, tweets=tweets, profiles=profiles)


def tweet(handle, created, rt=False, reply=False):
    return {"itemType": "tweet", "id": created, "url": f"https://x.com/{handle}/status/1",
            "createdAt": created, "authorUserName": handle,
            "isRetweet": rt, "isQuote": False, "isReply": reply}


def statuses(results):
    return {r.handle: r.status for r in results}


def test_fixture_week(members, week, rows):
    results = evaluate(members, run(rows), *week)
    assert statuses(results) == {"handle_mark": COMPLIED, "handle_a": COMPLIED, "handle_b": FLAGGED}
    # pinned May 2025 post is excluded; case-insensitive handle match keeps the quote
    assert [t["id"] for t in results[0].tweets] == ["1001", "1002"]


def test_start_boundary_counts(members, week):
    results = evaluate(members, run([tweet("handle_a", "2026-10-11T16:00:00Z")]), *week)
    assert statuses(results)["handle_a"] == COMPLIED


def test_end_boundary_excluded(members, week):
    results = evaluate(members, run([tweet("handle_a", "2026-10-18T16:00:00Z")]), *week)
    assert statuses(results)["handle_a"] == FLAGGED


def test_retweet_only_is_flagged(members, week):
    results = evaluate(members, run([tweet("handle_a", "2026-10-14T00:00:00Z", rt=True)]), *week)
    assert statuses(results)["handle_a"] == FLAGGED


def test_reply_excluded_by_default(members, week):
    results = evaluate(members, run([tweet("handle_a", "2026-10-14T00:00:00Z", reply=True)]), *week)
    assert statuses(results)["handle_a"] == FLAGGED


def test_actor_failure_is_unverified_for_all(members, week):
    results = evaluate(members, FetchResult(ok=False, error="boom"), *week)
    assert set(statuses(results).values()) == {UNVERIFIED}


def test_protected_account_is_unverified(members, week):
    rows = [{"itemType": "profile", "userName": "handle_b", "chargedForThis": False,
             "error": "This account is protected"}]
    results = evaluate(members, run(rows), *week)
    assert statuses(results)["handle_b"] == UNVERIFIED
    assert statuses(results)["handle_a"] == FLAGGED
