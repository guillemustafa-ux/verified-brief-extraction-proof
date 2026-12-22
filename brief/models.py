"""Data shapes. The real project would use the client's schema; this one stands in for it."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

FactField = Literal["sells", "sells_to", "notable"]
MatchKind = Literal["sentence_id", "exact", "normalized", "fuzzy"]


class Sentence(BaseModel):
    """One sentence of cleaned page text. `id` is what the model is asked to cite."""

    id: int
    text: str
    url: str


class ClaimedFact(BaseModel):
    """A fact as the model returns it, before any check."""

    field: FactField
    claim: str = Field(min_length=1)
    sentence_id: int | None = None
    quote: str | None = None


class ModelOutput(BaseModel):
    """What the model must return. Anything else fails validation and is retried."""

    facts: list[ClaimedFact]


class VerifiedFact(BaseModel):
    field: FactField
    claim: str
    evidence: str  # always the sentence as it appears on the page, never the model's quote
    url: str
    match: MatchKind


class DroppedFact(BaseModel):
    field: FactField
    claim: str
    reason: str


class Brief(BaseModel):
    company: str
    website: str
    sells: list[VerifiedFact] = []
    sells_to: list[VerifiedFact] = []
    notable: list[VerifiedFact] = []
    dropped: list[DroppedFact] = []


class CompanyResult(BaseModel):
    """One row of a batch run: a brief, or a clean skip with the reason."""

    company: str
    website: str
    status: Literal["ok", "skipped"]
    attempts: int
    brief: Brief | None = None
    skip_reason: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
