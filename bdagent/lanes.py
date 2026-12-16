"""Lane profiles: everything lane-specific lives in profiles/curiosity-<lane>.yaml, not in code."""
from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, ValidationError, model_validator

PROFILES_DIR = str(Path(__file__).resolve().parents[1] / "profiles")
LANES = ("buyers", "investors", "partners")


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

    @model_validator(mode="after")
    def _consistent(self) -> "Lane":
        if set(self.weights) != set(self.components):
            raise ValueError("weights and components must name the same parts")
        if abs(sum(self.weights.values()) - 1.0) > 1e-6:
            raise ValueError(f"weights must sum to 1.0, not {sum(self.weights.values())}")
        if not self.roles:
            raise ValueError("at least one role is needed")
        return self

    @property
    def signal_kinds(self) -> list[str]:
        return list(self.signal_queries)


def load_lane(name: str, profiles_dir: str = PROFILES_DIR) -> Lane:
    path = Path(profiles_dir) / f"curiosity-{name}.yaml"
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        return Lane.model_validate(data)
    except (OSError, yaml.YAMLError, ValidationError) as exc:
        raise ValueError(f"{path.name}: {exc}") from exc


def load_allowed_facts(profiles_dir: str = PROFILES_DIR) -> list[str]:
    """The only things a brief or draft may say about Curiosity (copied from curiosityai.co)."""
    data = yaml.safe_load((Path(profiles_dir) / "curiosity-facts.yaml").read_text(encoding="utf-8"))
    return [str(f) for f in data["facts"]]
