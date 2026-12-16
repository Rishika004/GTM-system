import pytest

from bdagent.sources.search import QuotaError, cached_serper, serper


def test_news_search_posts_to_news_with_country(fake_client):
    serper("GPU deal", "k", fake_client, gl="us", kind="news")
    assert fake_client.last_url.endswith("/news") and fake_client.last_json["gl"] == "us"


def test_news_results_carry_their_date(fake_client):
    fake_client.payload = {"news": [{"title": "T", "link": "https://x.com/a", "snippet": "S", "date": "3 days ago"},
                                    {"title": "U", "link": "https://x.com/b", "snippet": "S"}]}
    out = serper("q", "k", fake_client, kind="news")
    assert [r["date"] for r in out] == ["3 days ago", ""]


def test_cache_key_separates_country_and_kind(store, fake_client):
    cached_serper("q", "k", fake_client, store, gl="us")
    cached_serper("q", "k", fake_client, store, gl="in")
    cached_serper("q", "k", fake_client, store, gl="us", kind="news")
    cached_serper("q", "k", fake_client, store, gl="us")  # cached
    assert fake_client.calls == 3


def test_cap_raises_quota_error(store, fake_client):
    run = store.create_run("curiosity-buyers", "United States")
    store.set_counter(run.id, "serper_calls", 300)
    with pytest.raises(QuotaError):
        cached_serper("new q", "k", fake_client, store, run_id=run.id, max_calls=300)
    assert fake_client.calls == 0
