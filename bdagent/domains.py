"""Domain and name helpers shared by every stage."""
from __future__ import annotations

import re
from urllib.parse import urlparse


def domain_of(url: str | None) -> str | None:
    if not url:
        return None
    host = urlparse(url if "//" in url else "https://" + url).netloc.lower()
    return host.removeprefix("www.") or None


def normalise_name(name: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", name.lower())).strip()
