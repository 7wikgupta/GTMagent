"""Loads config/sprinto_pitch.yaml and decides whether drafting may run (D42)."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, ValidationError, model_validator

from ..config import DEFAULT_CONFIG_DIR, ConfigError

PLACEHOLDER = re.compile(r"\b(CONFIRM|TODO)\b")


class ValuePoint(BaseModel):
    id: str
    point: str
    source: str | None = None


class Signal(BaseModel):
    id: str
    priority: int
    detected_when: str
    angle: str
    ask: str | None = None      # replaces the stage's ask when this signal wins (D49)


class StageFraming(BaseModel):
    their_situation: str
    emphasis: str
    ask: str


class ProofPoint(BaseModel):
    claim: str
    source: str
    status: str

    @property
    def usable(self) -> bool:
        """Fails closed: only an explicit confirmation counts."""
        return (re.match(r"\s*(confirmed|approved)\b", self.status, re.I) is not None
                and not PLACEHOLDER.search(f"{self.claim} {self.source} {self.status}"))


class Pitch(BaseModel):
    what_sprinto_does: str
    value_points: list[ValuePoint] = Field(min_length=1)
    signals: list[Signal]
    fallback_angle: str
    stage_framing: dict[str, StageFraming]
    contact_framing: dict[str, str]
    proof_points: list[ProofPoint] = []
    tone: str
    banned_phrases: list[str]
    opt_out_line: str
    sender_name_and_title: str

    @model_validator(mode="after")
    def _refs(self) -> "Pitch":
        ids = {v.id for v in self.value_points}
        bad = [a for a in [self.fallback_angle, *(s.angle for s in self.signals)] if a not in ids]
        if bad:
            raise ValueError(f"angle(s) not in value_points: {bad}")
        if "unknown_stage" not in self.stage_framing:
            raise ValueError("stage_framing needs unknown_stage")
        return self

    def value_point(self, vid: str) -> ValuePoint:
        return next(v for v in self.value_points if v.id == vid)

    def ask(self, signal_id: str | None, stage: str) -> str:
        own = next((s.ask for s in self.signals if s.id == signal_id), None)
        return own or self.stage_framing[stage].ask

    @property
    def proof(self) -> tuple[str, ProofPoint] | None:
        """The first confirmed proof point, or none. Unconfirmed ones never leave this file."""
        return next(((f"proof_{i + 1}", p) for i, p in enumerate(self.proof_points) if p.usable), None)


def blocking_fields(raw: Any, path: str = "") -> list[str]:
    """Every field still holding CONFIRM or TODO, except proof points (those are just skipped)."""
    if isinstance(raw, dict):
        return [b for k, v in raw.items() if not (path == "" and k == "proof_points")
                for b in blocking_fields(v, f"{path}.{k}" if path else str(k))]
    if isinstance(raw, list):
        return [b for i, v in enumerate(raw) for b in blocking_fields(v, f"{path}[{i}]")]
    return [path] if isinstance(raw, str) and PLACEHOLDER.search(raw) else []


def load_pitch(config_dir: Path | None = None) -> tuple[Pitch, list[str]]:
    raw = yaml.safe_load(((config_dir or DEFAULT_CONFIG_DIR) / "sprinto_pitch.yaml").read_text())
    try:
        return Pitch.model_validate(raw), blocking_fields(raw)
    except ValidationError as e:
        raise ConfigError(f"sprinto_pitch.yaml is invalid:\n{e}") from e
