"""One Markdown brief per ranked account: who they are, why now, what to offer, who to talk to."""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

from ..lanes import Lane
from ..models import Business, Contact, Evidence


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "account"


def _iso(e: Evidence) -> str | None:
    m = re.match(r"\d{4}-\d{2}-\d{2}", e.date or "")
    return m.group() if m else None


def pick_offer(lane: Lane, allowed: list[str]) -> str:
    """The first allowed fact sharing a word with the lane's first angle, else the first allowed fact."""
    angle = next(iter(lane.angle.values()), "")
    words = {w for w in re.findall(r"[a-z0-9]+", angle.lower()) if len(w) > 3}
    for fact in allowed:
        if words & set(re.findall(r"[a-z0-9]+", fact.lower())):
            return fact
    return allowed[0] if allowed else ""


def write_brief(b: Business, facts: list[Evidence], contacts: list[Contact], lane: Lane, allowed: list[str],
                out_dir: Path) -> Path:
    from .check import corroborated

    folder = Path(out_dir) / "briefs"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{(b.rank or 0):02d}-{slug(b.name)}.md"
    about = [e.value for e in facts if e.field == "about" and e.verified]
    signals = [e for e in facts if e.field.startswith("signal:") and e.verified]
    signals.sort(key=lambda e: (_iso(e) is None, [-ord(c) for c in (_iso(e) or "")]))
    lines = [f"# {b.rank or '-'}. {b.name}", "", "## Who they are", ""]
    lines.append(f"- {about[0]}" if about else "- (the site gives no one-line description)")
    lines += [f"- Type: {b.sub_type or 'not stated'} · Site: {b.website or '-'} · Lane: {lane.name}", "",
              "## Why now", ""]
    if not signals:
        lines.append("- No checked signal (seed account).")
    for e in signals:
        kind = e.field.split(":", 1)[1]
        label = "" if corroborated(e, facts, b) else " (1 source)"
        lines.append(f'- {_iso(e) or "date not found"}: {kind}: {e.value} — "{e.quote}" ({e.source_url}){label}')
    lines += ["", "## What to offer", "", f"- {pick_offer(lane, allowed)}", "", "## People", ""]
    if not contacts:
        lines.append("- No named person found yet.")
    for c in contacts:
        angle = lane.angle.get(c.role_key or "", "")
        flag = " — check title" if not c.title_current else ""
        reach = c.email or c.linkedin_url or "no address found"
        lines.append(f"- {c.name}, {c.title or 'title not found'} ({c.role_key or 'role not set'}, {c.role}): "
                     f"{angle}. Reach: {reach}{flag}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
