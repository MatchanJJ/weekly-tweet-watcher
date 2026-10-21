"""verify-proof workflow: deep checks for /submit and /vouch, save, re-render, reply.

PAYLOAD holds the Discord interaction token, so it is never printed.
"""
import json
import os
import sys
from datetime import datetime, timedelta

from . import discord, fetcher, state
from .evaluate import COMPLIED, VOUCH_PENDING, kind_allowed
from .manual import canonical_url, parse_link
from .window import MNL, WEEK, format_range, is_open_week, open_weeks, week_start_of

# createdAt from the lookup and the date decoded from the ID should agree closely.
ID_CLOCK_SKEW = timedelta(minutes=5)


def _member_by_discord(members, discord_id):
    return next((m for m in members if str(m.get("discord_id")) == str(discord_id)), None)


def _week_label(start):
    return format_range(start, start + WEEK)


def _counted_ids(key, handle):
    scan = state.load_scan(key) or {}
    ids = {t["id"] for t in scan.get("members", {}).get(handle, {}).get("tweets", [])}
    return ids, {p["tweet_id"]: p for p in state.load_proofs(key) if p["handle"] == handle}


def _save_and_refresh(key, path, message, members, now):
    state.commit_and_push([path], message)
    try:
        return state.refresh_summary(key, members, now)
    except Exception as exc:
        print(f"summary edit failed: {exc}")
        return False


def handle_submit(payload, members, now, lookup=fetcher.lookup_tweet):
    member = _member_by_discord(members, payload.get("discord_id"))
    parsed = parse_link(payload.get("url", ""))
    if not parsed:
        return "That isn't a tweet link."
    if not member:
        return "You're not in the pact."
    handle, tweet_id, posted = parsed
    mine = state.handle_of(member)
    if handle != mine:
        return "That tweet isn't from your account."
    start = week_start_of(posted)
    if not is_open_week(start, now):
        return f"That tweet is from {posted.astimezone(MNL):%b} {posted.astimezone(MNL).day}; that week is closed."
    key = state.week_key(start)
    if (state.load_scan(key) or {}).get("phase") == state.FINAL:
        return "That week is closed."

    # 5. not already counted
    scanned, proofs = _counted_ids(key, mine)
    if tweet_id in scanned or proofs.get(tweet_id, {}).get("verified_by") in state.VERIFIED:
        return "Already counted, you're covered."
    if tweet_id in proofs:
        return "Already submitted; it's waiting for vouches."

    url = canonical_url(mine, tweet_id)
    proof = {"tweet_id": tweet_id, "url": url, "handle": mine,
             "created_at": posted.isoformat(), "at": now.isoformat()}

    # 6. exists and is public
    tweet = lookup(url, tweet_id)
    if tweet is None:
        proof["verified_by"] = VOUCH_PENDING
        path = state.write_proof(key, proof)
        _save_and_refresh(key, path, f"proof (vouch pending): {mine} {tweet_id}", members, now)
        return (f"I couldn't see that tweet automatically, so it's saved for {_week_label(start)} "
                f"and needs {state.VOUCHES_NEEDED} vouches. Ask the others to open it and run "
                f"`/vouch member:@{member['name']}`.")
    # 7. real author
    if tweet["author"] != mine:
        return "Author doesn't match your account."
    # 8. kind of post
    reason = kind_allowed(tweet)
    if reason:
        return reason
    # 9. inside the week, cross-checked with the ID date
    created = tweet["created_at"]
    if not (start <= created < start + WEEK) or abs(created - posted) > ID_CLOCK_SKEW:
        return "Posted outside the week."

    proof.update(verified_by="lookup", created_at=created.isoformat())
    path = state.write_proof(key, proof)
    edited = _save_and_refresh(key, path, f"proof: {mine} {tweet_id}", members, now)
    if edited:
        return f"Verified ✅ Counted for {_week_label(start)}; the summary is updated."
    return f"Verified ✅ Saved for {_week_label(start)}. Monday's summary will show you as complied."


def handle_vouch(payload, members, now):
    voucher = _member_by_discord(members, payload.get("discord_id"))
    target = _member_by_discord(members, payload.get("target_id"))
    if not voucher:
        return "You're not in the pact."
    if not target:
        return "That person isn't in the pact."
    if voucher is target:
        return "You can't vouch for yourself."
    t, v = state.handle_of(target), state.handle_of(voucher)
    for start in open_weeks(now):
        key = state.week_key(start)
        scan = state.load_scan(key) or {}
        if scan.get("phase") == state.FINAL:
            continue
        view = state.member_view(target, scan, state.load_proofs(key), state.load_vouches(key))
        if view["status"] != VOUCH_PENDING:
            continue
        if v in view["vouchers"]:
            return f"You've already vouched for {target['name']}."
        path = state.write_vouch(key, {"target": t, "voucher": v, "at": now.isoformat()})
        _save_and_refresh(key, path, f"vouch: {v} for {t}", members, now)
        count = len(view["vouchers"]) + 1
        if count >= state.VOUCHES_NEEDED:
            return f"Vouch recorded. {target['name']} is now complied (vouched) for {_week_label(start)}."
        return f"Vouch recorded for {target['name']} ({count}/{state.VOUCHES_NEEDED})."
    return f"{target['name']} has no proof waiting for vouches."


def main(now=None):
    payload = json.loads(os.environ["PAYLOAD"])
    token, app_id = payload.get("token"), os.environ.get("DISCORD_APP_ID")
    now = now or datetime.now(MNL)
    members = state.load_members()
    rc = 0
    try:
        if payload.get("action", "submit") == "vouch":
            reply = handle_vouch(payload, members, now)
        else:
            reply = handle_submit(payload, members, now)
    except Exception as exc:
        print(f"verify-proof failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        reply, rc = "Something went wrong checking that. Try again, or ask for a manual re-run.", 1
    print(f"reply: {reply}")
    if token and app_id:
        try:
            discord.edit_interaction_reply(app_id, token, reply)
        except Exception as exc:
            # Usually the 15-minute token expired; the summary edit already happened.
            print(f"couldn't send private reply: {type(exc).__name__}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
