"""The Oct 12–18 week judged from the actor's real output."""
import json
from pathlib import Path

from src.evaluate import COMPLIED, UNVERIFIED, evaluate

from src.window import judged_week

REAL = [
    {"name": "Mark", "x_handle": "Jadeadcs", "discord_id": "1"},
    {"name": "Robroi", "x_handle": "robneodev", "discord_id": "2"},
    {"name": "Jayrald", "x_handle": "Fuzz1_", "discord_id": "3"},
]


def test_real_week():
    rows = json.loads((Path(__file__).parent / "fixtures" / "run_real.json").read_text(encoding="utf-8"))
    from tests.test_fetcher import OK_RUN, FakeClient
    from src import fetcher
    result = fetcher.fetch(["Jadeadcs", "robneodev", "Fuzz1_"], "2026-10-11T16:00:00Z", "2026-10-18T15:59:59Z", client=FakeClient([OK_RUN], rows))
    assert result.unreadable == 1
    results = evaluate(REAL, result, *judged_week(week_start="2026-10-12"))
    # The noResults row means the actor couldn't read someone, so the quiet member
    # is "unverified" rather than "flagged".
    assert [(r.handle, r.status, len(r.tweets)) for r in results] == [
        ("jadeadcs", UNVERIFIED, 0), ("robneodev", COMPLIED, 2), ("fuzz1_", COMPLIED, 1)]


def test_every_account_unreadable_is_a_failed_scrape():
    """Run emERlzCNwa4yt9Zpi: 'Account not found, suspended, or unavailable' for all 3."""
    from tests.test_fetcher import OK_RUN, FakeClient
    from src import fetcher
    sleeps = []
    client = FakeClient([OK_RUN] * 4, [{"noResults": True}] * 3)
    result = fetcher.fetch(["Jadeadcs", "robneodev", "Fuzz1_"], "2026-10-11T16:00:00Z", "2026-10-18T15:59:59Z", client=client, sleep=sleeps.append)
    assert not result.ok and "couldn't read any account" in result.error
    assert len(client.calls) == 4                      # both scrapers, retried once
    statuses = {r.status for r in evaluate(REAL, result, *judged_week(week_start="2026-10-12"))}
    assert statuses == {UNVERIFIED}
