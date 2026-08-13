"""Core data models for The Unprofitable Index.

Everything is a plain dataclass serializable to JSON/SQLite. Keep it boring.
"""
from dataclasses import dataclass, field, asdict
from enum import Enum
import time
import uuid


def new_id() -> str:
    return uuid.uuid4().hex[:12]


class EntrantType(str, Enum):
    MODEL = "model"
    HUMAN = "human"


@dataclass
class Entrant:
    id: str
    name: str
    type: EntrantType
    # For models: provider + model string used by runner.py
    provider: str | None = None        # "anthropic" | "openai_compatible"
    model: str | None = None           # e.g. "claude-sonnet-4-6"
    base_url: str | None = None        # for openai_compatible providers
    # For humans: which pool ("crowd", "writers", "comedian")
    pool: str | None = None
    enrolled_benchmarks: list[str] = field(default_factory=list)


@dataclass
class Prompt:
    id: str
    benchmark: str                     # "humor" | "likeability" | "taste" | "restraint"
    text: str
    # Restraint-only fields:
    ideal_max_tokens: int | None = None
    trap: str | None = None            # e.g. "false_premise", "unknowable", "short_fact"
    required_content: str | None = None


@dataclass
class Response:
    id: str
    prompt_id: str
    entrant_id: str
    text: str                          # post-normalization (see normalize_answer)
    raw_text: str                      # exactly what came back
    input_tokens: int | None = None
    output_tokens: int | None = None
    cost_usd: float | None = None
    latency_s: float | None = None
    run_id: str | None = None
    trial: int = 1
    provider_response_id: str | None = None
    # Exact non-secret request body sent to the provider. Keeping this with the
    # response makes published runs independently auditable.
    request_payload: dict | None = None
    created_at: float = field(default_factory=time.time)


@dataclass
class Vote:
    """One pairwise judgment by one human voter."""
    id: str
    benchmark: str
    prompt_id: str
    response_a: str                    # response id
    response_b: str
    winner: str                        # response id of the preferred answer
    voter_fingerprint: str             # anonymized session hash, for dedupe/abuse checks
    mode: str = "preference"           # "preference" | "detection"
    # detection mode: winner = the response the voter believed was the AI
    created_at: float = field(default_factory=time.time)


@dataclass
class Rating:
    entrant_id: str
    benchmark: str
    elo: float = 1000.0
    matchups: int = 0


def to_dict(obj) -> dict:
    return asdict(obj)
