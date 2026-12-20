"""Lane profiles (profiles/<lane>.yaml) and the client the system works for (profiles/client.yaml)."""
from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, ValidationError, model_validator

PROFILES_DIR = str(Path(__file__).resolve().parents[1] / "profiles")
LANES = ("buyers", "investors", "partners")
RUN_PREFIX = "gtm-"
OLD_RUN_PREFIXES = ("curiosity-",)  # runs made before the rename still open


class Component(BaseModel):
    """One part of an account's score, worth 0 to 1 before its weight."""
    kind: Literal["signals", "keywords", "fit", "timing", "contact", "reach"]
    signals: list[str] = Field(default_factory=list)  # signal kinds summed, for kind "signals"
    keywords: list[str] = Field(default_factory=list)  # words looked for in checked facts, for kind "keywords"
    cap: float = 1.0  # summed signal weight that scores 1.0


class Lane(BaseModel):
    name: str
    region: str
    gl: Literal["us", "in"]
    lane_words: list[str]
    fit_tiers: dict[str, float]
    negative_keywords: list[str] = Field(default_factory=list)
    signal_queries: dict[str, list[str]]
    roles: dict[str, list[str]]  # role key -> titles; the first key is the economic buyer
    components: dict[str, Component]
    weights: dict[str, float]
    angle: dict[str, str]  # role key -> what that person hears
    names_hint: str = "the companies the stories are about."  # which companies in a news story are accounts
    # a signal whose queries are job titles: searched per account in its job posts, not in the news
    hiring_signal: str | None = None

    @model_validator(mode="after")
    def _consistent(self) -> "Lane":
        if set(self.weights) != set(self.components):
            raise ValueError("weights and components must name the same parts")
        if abs(sum(self.weights.values()) - 1.0) > 1e-6:
            raise ValueError(f"weights must sum to 1.0, not {sum(self.weights.values())}")
        if not self.roles:
            raise ValueError("at least one role is needed")
        if self.hiring_signal and self.hiring_signal not in self.signal_queries:
            raise ValueError(f"hiring_signal {self.hiring_signal!r} is not one of the signal_queries")
        return self

    @property
    def signal_kinds(self) -> list[str]:
        return list(self.signal_queries)


def load_lane(name: str, profiles_dir: str = PROFILES_DIR) -> Lane:
    path = Path(profiles_dir) / f"{name}.yaml"
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        return Lane.model_validate(data)
    except (OSError, yaml.YAMLError, ValidationError) as exc:
        raise ValueError(f"{path.name}: {exc}") from exc


class Client(BaseModel):
    """The company the system finds accounts for. Messages name it in the third person."""
    name: str
    short_name: str
    source: str = ""
    facts: list[str]


def load_client(profiles_dir: str = PROFILES_DIR) -> Client:
    data = yaml.safe_load((Path(profiles_dir) / "client.yaml").read_text(encoding="utf-8"))
    return Client.model_validate({**data, "facts": [str(f) for f in data["facts"]]})


def load_allowed_facts(profiles_dir: str = PROFILES_DIR) -> list[str]:
    """The only things a brief or draft may say about the client (copied from its own site)."""
    return load_client(profiles_dir).facts


def lane_of(industry: str) -> str | None:
    """The lane a run belongs to, from its name ("gtm-buyers"); None for anything else."""
    for prefix in (RUN_PREFIX, *OLD_RUN_PREFIXES):
        if industry.startswith(prefix) and industry[len(prefix):] in LANES:
            return industry[len(prefix):]
    return None
