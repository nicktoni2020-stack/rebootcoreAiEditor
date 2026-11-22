"""Input contracts for the queue's supported job types."""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, StringConstraints, model_validator

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
Duration = Annotated[float, Field(strict=True, gt=0, allow_inf_nan=False)]


class MediaItem(BaseModel):
    id: Name
    duration_seconds: Duration
    tags: list[Name] = Field(default_factory=list, max_length=32)


class PlannerInput(BaseModel):
    clips: list[MediaItem] = Field(max_length=500)
    scenes: list[MediaItem] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def unique_ids(self):
        for label, items in (("clip", self.clips), ("scene", self.scenes)):
            if len({item.id for item in items}) != len(items):
                raise ValueError(f"Duplicate {label} IDs")
        return self


class PingJob(BaseModel):
    kind: Literal["ping"]
    payload: dict[str, Any] = Field(default_factory=dict)


class PlannerJob(BaseModel):
    kind: Literal["asset_planner"]
    payload: PlannerInput


NewJob = Annotated[PingJob | PlannerJob, Field(discriminator="kind")]
