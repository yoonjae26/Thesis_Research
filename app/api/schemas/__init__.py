"""Typed request/response schemas (spec §4.3, §7)."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Lang = Literal["vi", "en", "ko"]
Provider = Literal["openalex", "crossref", "arxiv"]


class ProjectCreate(BaseModel):
    title: str = Field(min_length=3, max_length=300)
    research_question: str = Field(min_length=10, max_length=2000)
    scope: str = Field(default="", max_length=2000)
    language: Lang = "vi"
    max_sources: int = Field(default=10, ge=3, le=15)
    providers: list[Provider] = Field(default_factory=lambda: ["openalex", "crossref", "arxiv"], min_length=1)

    @field_validator("title", "research_question")
    @classmethod
    def strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("must not be blank")
        return v


class ProjectUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=300)
    research_question: str | None = Field(default=None, min_length=10, max_length=2000)
    scope: str | None = Field(default=None, max_length=2000)
    language: Lang | None = None
    max_sources: int | None = Field(default=None, ge=3, le=15)
    providers: list[Provider] | None = None


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    title: str
    research_question: str
    scope: str
    language: str
    max_sources: int
    providers: list[str]
    status: str
    display_i18n: dict | None = None
    created_at: datetime
    updated_at: datetime


class PlanBody(BaseModel):
    request_summary: str
    sub_questions: list[str] = Field(min_length=1, max_length=6)
    keywords: dict[str, list[str]] = Field(default_factory=dict)
    search_queries: list[str] = Field(min_length=1, max_length=6)
    inclusion_criteria: list[str] = Field(default_factory=list)
    exclusion_criteria: list[str] = Field(default_factory=list)
    outline: list[str] = Field(default_factory=list)
    year_from: int | None = Field(default=None, ge=1900, le=2100)


class PlanUpdate(BaseModel):
    plan: PlanBody | None = None
    approve: bool = False


class PlanOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    version: int
    approved_by_user: bool
    plan_json: dict
    created_at: datetime


class SourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    cite_key: str
    provider: str
    external_id: str
    title: str
    authors_json: list[str]
    abstract: str | None
    publication_year: int | None
    venue: str | None
    doi: str | None
    url: str | None
    source_type: str
    verification_status: str
    missing_fields: list[str]
    selected: bool
    relevance: str | None = None
    relevance_reason: str | None = None


class SourceSelect(BaseModel):
    selected: bool


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    source_id: int | None
    filename: str
    page_count: int
    processing_status: str
    error_message: str | None
    created_at: datetime


class RunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    step: str
    status: str
    current_step: str
    progress_message: str
    error_message: str | None
    started_at: datetime
    finished_at: datetime | None


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    step: str
    level: str
    message: str
    created_at: datetime


class StatusOut(BaseModel):
    project_status: str
    run: RunOut | None
    events: list[EventOut]


class StepStarted(BaseModel):
    run_id: int
    step: str
    status: str = "running"


class ReportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    title: str
    content_markdown: str
    validation_json: dict
    version: int
    created_at: datetime


class ReportEdit(BaseModel):
    content_markdown: str = Field(min_length=20, max_length=500_000)
