"""The Oct 12–18 week judged from the actor's real output."""
import json
from pathlib import Path

from src.evaluate import COMPLIED, FLAGGED, evaluate
from src.fetcher import FetchResult, normalise
from src.window import judged_week

REAL = [
    {"name": "Mark", "x_handle": "Jadeadcs", "discord_id": "1"},
    {"name": "Robroi", "x_handle": "robneodev", "discord_id": "2"},
    {"name": "Jayrald", "x_handle": "Fuzz1_", "discord_id": "3"},
]


def test_real_week():
    rows = json.loads((Path(__file__).parent / "fixtures" / "run_real.json").read_text(encoding="utf-8"))
    results = evaluate(REAL, FetchResult(True, *normalise(rows)), *judged_week(week_start="2026-10-12"))
    assert [(r.handle, r.status, len(r.tweets)) for r in results] == [
        ("jadeadcs", FLAGGED, 0), ("robneodev", COMPLIED, 2), ("fuzz1_", COMPLIED, 1)]
