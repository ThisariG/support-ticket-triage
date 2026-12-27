"""Shapes for what comes in (a ticket) and what the foundation model must return."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class TicketIn(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    ticket_id: str = Field(default="unknown", max_length=64)
    subject: str = Field(default="", max_length=300)
    body: str = Field(min_length=5, max_length=8000)


class TicketBrief(BaseModel):
    """The only output shape we accept from the foundation model."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    summary: str = Field(min_length=10, max_length=500)
    customer_impact: Literal["low", "medium", "high"]
    next_steps: list[str] = Field(min_length=1, max_length=5)
    handover_note: str = Field(min_length=20, max_length=1200)

    @field_validator("next_steps")
    @classmethod
    def short_steps(cls, steps: list[str]) -> list[str]:
        for step in steps:
            if not 3 <= len(step.strip()) <= 200:
                raise ValueError("each next step must be 3-200 characters")
        return [s.strip() for s in steps]
