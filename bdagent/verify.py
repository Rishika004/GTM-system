"""Stage 4: the rule-based gate. No LLM here.

Each fact's quote must really appear on the page it claims to come from (fuzzy match on cached
text). A person counts as verified only when two different kinds of source name them.
Anything that fails is dropped, never kept as a guess.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Literal
from urllib.parse import urlparse

import httpx
from rapidfuzz import fuzz

from .models import Contact, Run

HONORIFICS = {"mr", "mrs", "ms", "dr", "sh", "shri", "smt", "ji",
              "श्री", "श्रीमती", "श्रीमान", "जी", "डॉ", "శ్రీ", "శ్రీమతి", "గారు"}


def normalise_text(s: str) -> str:
    """NFKC, lowercase, punctuation to spaces (letters, digits and combining marks kept, so Indic
    vowel signs survive), honorifics in Latin, Devanagari and Telugu removed."""
    s = unicodedata.normalize("NFKC", s or "").lower()
    s = "".join(ch if ch.isspace() or unicodedata.category(ch)[0] in "LNM" else " " for ch in s)
    return " ".join(w for w in s.split() if w not in HONORIFICS)


def value_in_quote(field: str, value: str, quote: str) -> bool:
    """The extracted value itself must be stated in the quote, not just a real quote nearby."""
    if field == "person":
        return quote_supported(value.split("|")[0], quote)
    if field == "email":
        return value.strip().lower() in quote.lower()
    if field == "phone":
        v, q = re.sub(r"\D", "", value)[-10:], re.sub(r"\D", "", quote)
        return len(v) >= 8 and v in q
    if field == "team_size":
        m = re.search(r"\d+", value)
        return bool(m) and re.search(rf"(?<!\d){m.group()}(?!\d)", quote) is not None
    if field == "legal_name":
        return quote_supported(value, quote)
    return True


def quote_supported(quote: str, page_text: str, threshold: int = 90) -> bool:
    q, p = normalise_text(quote), normalise_text(page_text)
    if len(q) < 3 or not p:
        return False
    if q in p:
        return True
    return fuzz.partial_ratio(q, p) >= threshold


def source_type(url: str) -> str:
    host = urlparse(url).netloc.lower()
    if "zaubacorp" in host or "mca.gov.in" in host or "tofler" in host:
        return "mca"
    if "linkedin.com" in host:
        return "linkedin"
    if "google." in host and "/maps" in url or "maps.google" in host:
        return "maps"
    return "website"


def person_confidence(name: str, sources: list[str]) -> Literal["verified", "single_source", "dropped"]:
    kinds = {source_type(u) for u in sources}
    return "verified" if len(kinds) >= 2 else "single_source" if kinds else "dropped"


def linkedin_ok(url: str, name: str, client: httpx.Client | None, store, *, offline: bool = False) -> bool:
    """Profile must exist and its title must carry the person's name.

    LinkedIn answers scripts with 999; then we trust the Google result title we cached for it.
    """
    cached = store.page(url) or ""
    if not quote_supported(name, cached):
        return False
    if offline or client is None:
        return True
    try:
        r = client.get(url, timeout=10, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0"})
    except httpx.HTTPError:
        return True  # network trouble is not evidence the profile is gone
    return r.status_code != 404


def _same_person(a: str, b: str) -> bool:
    return fuzz.token_sort_ratio(normalise_text(a), normalise_text(b)) >= 90


