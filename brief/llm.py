"""The model interface, the prompt, and a scripted fake model for offline tests.

There are no OpenAI or Anthropic adapters in this repository. A provider plugs in by
implementing `LLMClient.complete()` and returning the token counts its API reports.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from .models import Sentence

SYSTEM_PROMPT = """You write short research briefs about a company from its own website.
Use only the numbered sentences you are given. For every fact, cite the number of the
sentence that supports it in "sentence_id" and copy that sentence's words in "quote".
If no sentence supports a fact, leave the fact out. Never use outside knowledge.
Return JSON only: {"facts": [{"field": "sells" | "sells_to" | "notable",
"claim": "...", "sentence_id": 0, "quote": "..."}]}"""


def build_prompt(company: str, sentences: list[Sentence]) -> str:
    lines = [f"Company: {company}", "", "Sentences from the company's website:"]
    lines += [f"[{s.id}] {s.text}" for s in sentences]
    lines += ["", "List what they sell, who they sell to, and anything notable "
                  "(a new product, hiring, a milestone)."]
    return "\n".join(lines)


@dataclass(frozen=True)
class LLMResult:
    text: str
    input_tokens: int
    output_tokens: int


class LLMClient(Protocol):
    model: str

    async def complete(self, system: str, prompt: str) -> LLMResult: ...


@dataclass(frozen=True)
class Price:
    """USD per million tokens. Set from the provider's price list; nothing is hardcoded."""

    input_per_mtok: float
    output_per_mtok: float

    def cost(self, input_tokens: int, output_tokens: int) -> float:
        return (input_tokens * self.input_per_mtok + output_tokens * self.output_per_mtok) / 1_000_000


@dataclass
class FakeLLM:
    """Returns scripted replies in order. An Exception in the script is raised instead."""

    replies: list[str | Exception]
    model: str = "fake-model"
    input_tokens: int = 1_000
    output_tokens: int = 200
    prompts: list[str] = field(default_factory=list)

    async def complete(self, system: str, prompt: str) -> LLMResult:
        self.prompts.append(prompt)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return LLMResult(reply, self.input_tokens, self.output_tokens)
