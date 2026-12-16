"""Runs the stages in order over one SQLite file. Every stage skips work already done, so
`bdagent accounts --resume <run_id>` picks up where a failure stopped."""
from __future__ import annotations

import httpx

from .cache import OfflineMiss
from .llm import ConfigError, DailyLimitReached, LLMRefused
from .sources.search import QuotaError

RECOVERABLE: tuple[type[BaseException], ...] = (QuotaError, httpx.HTTPError, LLMRefused, ConfigError, OfflineMiss,
                                                DailyLimitReached)
import pydantic

RECOVERABLE += (pydantic.ValidationError,)
try:
    import anthropic

    RECOVERABLE += (anthropic.APIError,)
except ImportError:  # pragma: no cover
    pass
try:
    from google.genai import errors as _genai_errors

    RECOVERABLE += (_genai_errors.APIError,)
except ImportError:  # pragma: no cover
    pass


class StageError(Exception):
    def __init__(self, stage: str, message: str, business_id: str | None = None, url: str | None = None,
                 retry_cmd: str | None = None):
        super().__init__(message)
        self.stage, self.message, self.business_id, self.url, self.retry_cmd = stage, message, business_id, url, retry_cmd

    def __str__(self) -> str:
        return (f"Stage '{self.stage}' failed: {self.message}\n"
                f"  business: {self.business_id or '-'}\n  url: {self.url or '-'}\n"
                f"  retry: {self.retry_cmd or '-'}")


def _failing_business(store, run_id: str, stage: str) -> str | None:
    for b in store.businesses(run_id):
        if stage not in b.stage_done and b.status != "rejected":
            return b.id
    return None


def _url_of(exc: BaseException) -> str | None:
    req = getattr(exc, "request", None)
    try:
        return str(req.url) if req is not None else None
    except Exception:  # noqa: BLE001
        return None
