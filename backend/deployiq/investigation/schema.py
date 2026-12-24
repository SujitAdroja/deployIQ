"""The investigation output contract shared by both engines."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class EvidenceItem(BaseModel):
    type: Literal["log", "diff", "deployment", "error", "config"]
    ref: str = Field(max_length=300)
    quote: str = Field(max_length=2000)
    why: str = Field(default="", max_length=1000)


class RuledOut(BaseModel):
    deployment: str
    why: str = ""


class ProposedAction(BaseModel):
    type: Literal["rollback", "pull_request", "set_env_var"]
    why: str = ""
    risk: str = ""
    params: dict = Field(default_factory=dict)


class InvestigationResult(BaseModel):
    summary: str = Field(max_length=4000)
    status: Literal["confirmed", "hypothesis", "inconclusive"]
    confidence: Literal["high", "medium", "low"]
    cause_service: str | None = None
    cause_deployment: str | None = None
    cause_commit: str | None = None
    affected_services: list[str] = Field(default_factory=list)
    evidence: list[EvidenceItem] = Field(default_factory=list)
    ruled_out: list[RuledOut] = Field(default_factory=list)
    actions: list[ProposedAction] = Field(default_factory=list)
    verify: list[str] = Field(default_factory=list)
