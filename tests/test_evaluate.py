from src.evaluate import COMPLIED, FLAGGED, UNVERIFIED, evaluate
from src.fetcher import FetchResult, normalise


def run(rows):
    tweets, profiles = normalise(rows)
    return FetchResult(ok=True, tweets=tweets, profiles=profiles)


def tweet(handle, created, rt=False, reply=False):
    return {"id": "1", "created_at": created, "user": {"username": handle},
            "retweeted_status": {"id": "2"} if rt else None, "is_quote_status": False, "is_reply": reply}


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


def test_fetch_failure_is_unverified_for_all(members, week):
    results = evaluate(members, FetchResult(ok=False, error="boom"), *week)
    assert set(statuses(results).values()) == {UNVERIFIED}


def test_unreadable_or_protected_account_is_unverified(members, week):
    result = FetchResult(ok=True, profiles={"handle_b": {"error": "HTTP 404: User not found"},
                                            "handle_a": {"username": "handle_a", "protected": True},
                                            "handle_mark": {"username": "handle_mark"}})
    results = evaluate(members, result, *week)
    assert statuses(results) == {"handle_mark": FLAGGED, "handle_a": UNVERIFIED, "handle_b": UNVERIFIED}
    assert results[2].reason == "HTTP 404: User not found"
