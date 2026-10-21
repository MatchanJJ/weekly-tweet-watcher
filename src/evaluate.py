"""Per-member status and qualifying tweets."""
from dataclasses import dataclass, field

COMPLIED = "complied"
FLAGGED = "flagged"            # no tweets found yet; can still submit proof
UNVERIFIED = "unverified"      # scan failed for this member
VOUCH_PENDING = "vouch_pending"
MISSED = "missed"              # only ever set by finalize

# Open decisions from the design doc; flip here if the group decides otherwise.
ALLOW_REPLIES = False
ALLOW_QUOTES = True


@dataclass
class MemberResult:
    member: dict
    status: str
    tweets: list = field(default_factory=list)
    reason: str = ""

    @property
    def handle(self):
        return self.member["x_handle"].lstrip("@").lower()


def qualifies(tweet, handle, start, end, allow_replies=ALLOW_REPLIES, allow_quotes=ALLOW_QUOTES):
    if tweet["author"] != handle.lstrip("@").lower():
        return False
    if not (start <= tweet["created_at"] < end):
        return False
    return kind_allowed(tweet, allow_replies, allow_quotes) is None


def kind_allowed(tweet, allow_replies=ALLOW_REPLIES, allow_quotes=ALLOW_QUOTES):
    """Return a rejection reason if this kind of post doesn't count, else None."""
    if tweet["is_retweet"]:
        return "Retweets don't count."
    if tweet["is_reply"] and not allow_replies:
        return "Replies don't count."
    if tweet["is_quote"] and not allow_quotes:
        return "Quote tweets don't count."
    return None


def profile_error(row):
    """Return a reason string if the actor's profile row reports a problem, else None."""
    if not row:
        return None
    for key in ("error", "errorMessage", "errorDescription"):
        if row.get(key):
            return str(row[key])
    if row.get("isProtected") or row.get("protected"):
        return "account is protected"
    # The actor doesn't charge for protected, suspended or missing accounts.
    if row.get("chargedForThis") is False:
        return str(row.get("message") or "actor could not read this account")
    return None


def evaluate(members, fetch_result, start, end):
    results = []
    for member in members:
        handle = member["x_handle"].lstrip("@").lower()
        if not fetch_result.ok:
            results.append(MemberResult(member, UNVERIFIED, reason=fetch_result.error or "scrape failed"))
            continue
        tweets = sorted(
            (t for t in fetch_result.tweets if qualifies(t, handle, start, end)),
            key=lambda t: t["created_at"])
        if tweets:
            results.append(MemberResult(member, COMPLIED, tweets))
            continue
        reason = profile_error(fetch_result.profiles.get(handle))
        if not reason and handle not in fetch_result.profiles and getattr(fetch_result, "unreadable", 0):
            # The actor couldn't read some account without saying which; it may be this one.
            reason = "scraper couldn't read this account"
        if reason:
            results.append(MemberResult(member, UNVERIFIED, reason=reason))
        else:
            results.append(MemberResult(member, FLAGGED))
    return results
