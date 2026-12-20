import httpx
import pytest

from bdagent.sources.search import QuotaError
from bdagent.sources.theirstack import job_signals
from bdagent.verify import quote_supported


def test_job_posting_becomes_a_quote_checkable_signal(store, fake_client_theirstack):
    ev = job_signals("together.ai", ["GPU Infrastructure Engineer"], "k", fake_client_theirstack, store,
                     kind="gpu_hiring")
    assert ev[0].field == "signal:gpu_hiring" and ev[0].date == "2026-11-20"
    assert ev[0].value == "Senior GPU Infrastructure Engineer"
    assert ev[0].quote in store.page(ev[0].source_url)
    assert quote_supported(ev[0].quote, store.page(ev[0].source_url))
    sent = fake_client_theirstack.last_json
    assert sent["company_domain_or"] == ["together.ai"] and sent["job_title_or"] == ["GPU Infrastructure Engineer"]
    assert sent["posted_at_max_age_days"] == 365 and sent["limit"] == 10


def test_without_key_returns_nothing(store, fake_client):
    assert job_signals("x.ai", ["HPC"], None, fake_client, store) == [] and fake_client.calls == 0


def test_credits_are_counted(store, fake_client_theirstack):
    run = store.create_run("curiosity-buyers", "United States")
    job_signals("x.ai", ["HPC"], "k", fake_client_theirstack, store, run_id=run.id)
    assert store.get_run(run.id).counters["theirstack_credits"] == 1


def test_cap_raises_quota_error(store, fake_client_theirstack):
    run = store.create_run("curiosity-buyers", "United States")
    store.set_counter(run.id, "theirstack_credits", 150)
    with pytest.raises(QuotaError):
        job_signals("x.ai", ["HPC"], "k", fake_client_theirstack, store, run_id=run.id, max_credits=150)
    assert fake_client_theirstack.calls == 0


def test_refused_key_raises_quota_error(store):
    class Refusing:
        calls = 0

        def post(self, url, **kw):
            return httpx.Response(402, json={}, request=httpx.Request("POST", url))

    with pytest.raises(QuotaError):
        job_signals("x.ai", ["HPC"], "k", Refusing(), store)


def test_offline_uses_the_cache_and_never_calls(store, fake_client_theirstack):
    first = job_signals("x.ai", ["HPC"], "k", fake_client_theirstack, store)
    again = job_signals("x.ai", ["HPC"], None, fake_client_theirstack, store, offline=True)
    assert [e.value for e in again] == [e.value for e in first] and fake_client_theirstack.calls == 1


def test_job_signals_use_the_kind_they_are_given(store, fake_client_theirstack):
    ev = job_signals("together.ai", ["GPU Infrastructure Engineer"], "k", fake_client_theirstack, store,
                     kind="engineering_hiring")
    assert ev and all(e.field == "signal:engineering_hiring" for e in ev)
