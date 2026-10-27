from datetime import datetime

import pytest

from src import blog, main
from src.window import MNL, judged_week

SITE = "https://chicocaine.dev"
PAGE = '<script type="module" crossorigin src="/assets/index-Cqj_FKQs.js"></script>'
# The post list as it appears in chicocaine.dev's minified script (Oct 2026).
SCRIPT = ("var _r=[{to:`/blog`,label:`_blog`}];Er=[{id:`entry_01`,title:`The Cost of Efficiency`,"
          "date:`10-10-2026`,label:`entry_01.md`},{id:`entry_02`,title:`Secure Boot Incident`,"
          "date:`24-10-2026`,label:`entry_02.md`}];function Dr(){}")


class FakeResponse:
    def __init__(self, status, text):
        self.status_code, self.text = status, text


def site(page=PAGE, script=SCRIPT, status=200):
    def get(url, timeout):
        get.calls.append(url)
        return FakeResponse(status, page if url == SITE else script)
    get.calls = []
    return get


def test_reads_posts_from_the_app_script():
    get = site()
    posts = blog.posts(SITE, get)
    assert get.calls == [SITE, "https://chicocaine.dev/assets/index-Cqj_FKQs.js"]
    assert posts[1] == {"id": "blog:entry_02", "url": "https://chicocaine.dev/blog/entry_02",
                        "title": "Secure Boot Incident", "date": datetime(2026, 10, 24, tzinfo=MNL)}


def test_posts_in_week():
    start, end = judged_week(week_start="2026-10-19")
    assert [p["id"] for p in blog.posts_in(SITE, start, end, site())] == ["blog:entry_02"]
    start, end = judged_week(week_start="2026-10-12")
    assert blog.posts_in(SITE, start, end, site()) == []


def test_changed_site_is_an_error_not_no_posts():
    with pytest.raises(blog.BlogError):
        blog.posts(SITE, site(script="var x=1"))
    with pytest.raises(blog.BlogError):
        blog.posts(SITE, site(page="<html></html>"))
    with pytest.raises(blog.BlogError):
        blog.posts(SITE, site(status=503))


ED = {"name": "Eduard", "x_handle": "_chicocaine", "discord_id": "4", "blog": SITE}


def test_blog_rescues_a_flagged_member():
    start, end = judged_week(week_start="2026-10-19")
    entries = {"_chicocaine": {"status": "flagged", "reason": "", "tweets": []}}
    main.check_blogs([ED], entries, start, end, site())
    assert entries["_chicocaine"] == {"status": "complied", "reason": "blog post", "tweets": [
        {"id": "blog:entry_02", "url": "https://chicocaine.dev/blog/entry_02"}]}


def test_blog_not_checked_when_tweets_count_or_no_blog():
    start, end = judged_week(week_start="2026-10-19")
    get = site()
    tweeted = {"status": "complied", "reason": "", "tweets": [{"id": "1", "url": "u"}]}
    entries = {"_chicocaine": dict(tweeted), "b": {"status": "flagged", "reason": "", "tweets": []}}
    main.check_blogs([ED, {"name": "B", "x_handle": "b"}], entries, start, end, get)
    assert get.calls == [] and entries["_chicocaine"] == tweeted and entries["b"]["status"] == "flagged"


def test_unreadable_blog_keeps_the_tweet_result():
    start, end = judged_week(week_start="2026-10-19")
    entries = {"_chicocaine": {"status": "unverified", "reason": "HTTP 500", "tweets": []}}
    main.check_blogs([ED], entries, start, end, site(status=503))
    assert entries["_chicocaine"]["status"] == "unverified"
