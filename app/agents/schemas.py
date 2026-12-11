"""Output schemas for each LLM task (validated, with bounded retries)."""
from typing import Literal

from pydantic import BaseModel, Field


class Keywords(BaseModel):
    main: list[str] = Field(default_factory=list)
    related: list[str] = Field(default_factory=list)


class PlanOut(BaseModel):
    request_summary: str
    sub_questions: list[str] = Field(min_length=1, max_length=6)
    keywords: Keywords
    search_queries: list[str] = Field(min_length=1, max_length=6)
    inclusion_criteria: list[str] = Field(default_factory=list)
    exclusion_criteria: list[str] = Field(default_factory=list)
    outline: list[str] = Field(default_factory=list)
    year_from: int | None = None


class SummaryOut(BaseModel):
    summary: str
    objective: str = ""
    method: str = ""
    data: str = ""
    results: str = ""
    limitations: str = ""
    evidence_chunks: list[str] = Field(default_factory=list)


class CitedPoint(BaseModel):
    text: str
    citations: list[str] = Field(default_factory=list)


class CompareOut(BaseModel):
    similarities: list[CitedPoint] = Field(default_factory=list)
    differences: list[CitedPoint] = Field(default_factory=list)
    research_gaps: list[CitedPoint] = Field(default_factory=list)


class SynthesisOut(BaseModel):
    status: Literal["supported", "partial", "insufficient"]
    paragraphs: list[CitedPoint] = Field(default_factory=list)
    uncertainty: str = ""


class ReportOut(BaseModel):
    executive_summary: list[CitedPoint] = Field(min_length=1)
    background: list[CitedPoint] = Field(min_length=1)
    discussion: list[CitedPoint] = Field(min_length=1)
    limitations: list[CitedPoint] = Field(default_factory=list)
    conclusion: list[CitedPoint] = Field(min_length=1)
    future_directions: list[CitedPoint] = Field(default_factory=list)


class CheckOut(BaseModel):
    verdict: Literal["supported", "partial", "not_supported"]
    reason: str = ""


class ScreenItem(BaseModel):
    key: str
    relevance: Literal["high", "medium", "low"]
    reason: str = ""


class ScreenOut(BaseModel):
    decisions: list[ScreenItem]
