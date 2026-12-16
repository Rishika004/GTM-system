import pytest

from bdagent.settings import Settings


@pytest.fixture
def settings_with_tests():
    return Settings(
        _env_file=None,
        test_email="me@test.com",
        test_linkedin_url="https://www.linkedin.com/in/me-test",
        test_phone="+919999999999",
    )


from typing import Any

from pydantic import BaseModel


class FakeLLM:
    """Returns canned responses keyed by schema class name (json) or "text"."""

    def __init__(self, responses: dict[str, Any] | None = None):
        self.responses = responses or {}
        self.calls: list[tuple[str, str]] = []
        self.usage = {"input_tokens": 0, "output_tokens": 0}

    def json(self, system: str, prompt: str, schema: type[BaseModel]) -> BaseModel:
        self.calls.append((schema.__name__, prompt))
        r = self.responses[schema.__name__]
        r = r(prompt) if callable(r) else r
        return r if isinstance(r, BaseModel) else schema.model_validate(r)

    def text(self, system: str, prompt: str) -> str:
        self.calls.append(("text", prompt))
        r = self.responses.get("text", "ok")
        return r(prompt) if callable(r) else r


@pytest.fixture
def fake_llm():
    return FakeLLM


@pytest.fixture
def store(tmp_path):
    from bdagent.db import Store

    return Store(str(tmp_path / "t.db"))


class FakeHTTP:
    """Stands in for httpx.Client.post: records each call and answers with canned Serper-style JSON."""

    def __init__(self, payload: dict | None = None):
        import httpx

        self._httpx = httpx
        self.payload = payload if payload is not None else {"organic": [], "news": []}
        self.calls = 0
        self.last_url = None
        self.last_json = None

    def post(self, url, json=None, headers=None, timeout=None):
        self.calls += 1
        self.last_url, self.last_json = url, json
        body = self.payload(url, json) if callable(self.payload) else self.payload
        return self._httpx.Response(200, json=body, request=self._httpx.Request("POST", url))

    def get(self, url, **kw):
        """Pages are never fetched in tests: answer like LinkedIn does to scripts (999, no page)."""
        self.gets = getattr(self, "gets", 0) + 1
        return self._httpx.Response(999, text="", request=self._httpx.Request("GET", url))


@pytest.fixture
def fake_client():
    return FakeHTTP()


THEIRSTACK_JOB = {
    "job_title": "Senior GPU Infrastructure Engineer",
    "url": "https://jobs.example.com/together/123",
    "date_posted": "2026-11-20",
    "description": "We are hiring a Senior GPU Infrastructure Engineer to run large H100 and B200 clusters "
                   "for training and inference. You will own capacity planning across data centers.",
}


@pytest.fixture
def fake_client_theirstack():
    return FakeHTTP({"data": [THEIRSTACK_JOB], "metadata": {"total_results": 1}})
