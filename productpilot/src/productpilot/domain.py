from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator


NonEmptyText = Annotated[str, Field(min_length=1, max_length=200)]
NonNegativeInt = Annotated[int, Field(ge=0)]
PositiveInt = Annotated[int, Field(gt=0)]


class RunState(StrEnum):
    CREATED = "CREATED"
    EVIDENCE_READY = "EVIDENCE_READY"
    TREND_REVIEW = "TREND_REVIEW"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class ReviewDecision(StrEnum):
    APPROVE = "APPROVE"
    REJECT = "REJECT"


class ProjectCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: NonEmptyText
    categories: Annotated[list[NonEmptyText], Field(min_length=1)]
    regions: Annotated[list[NonEmptyText], Field(min_length=1)]
    price_band_cny: tuple[NonNegativeInt, PositiveInt]

    @model_validator(mode="after")
    def validate_price_band(self) -> "ProjectCreate":
        minimum, maximum = self.price_band_cny
        if minimum >= maximum:
            raise ValueError("price_band_cny minimum must be lower than maximum")
        return self


class ProjectRecord(ProjectCreate):
    id: UUID = Field(default_factory=uuid4)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class RunRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID = Field(default_factory=uuid4)
    project_id: UUID
    thread_id: str
    state: RunState = RunState.CREATED
    checkpoint: dict[str, object] = Field(default_factory=dict)
    error: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ReviewCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    decision: ReviewDecision
    comment: Annotated[str, Field(max_length=1000)] = ""


class ReviewRecord(ReviewCreate):
    id: UUID = Field(default_factory=uuid4)
    run_id: UUID
    gate: NonEmptyText
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
