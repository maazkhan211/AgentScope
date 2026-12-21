"""Task definitions (YAML files in ``tasks/``)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

from agentscope.core.enums import Difficulty, TaskType

_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{1,60}$")


class DatasetInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    license: str
    source: str | None = None
    synthetic: bool = True


class TaskSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    type: TaskType
    title: str
    description: str = ""
    difficulty: Difficulty | None = None
    dataset: DatasetInfo
    generator: str  # name in agentscope.tasks.generators.GENERATORS
    n_dev: int = Field(default=5, ge=0, le=500)
    n_test: int = Field(default=20, ge=1, le=2000)
    seed: int = 1
    primary_metric: str
    pass_threshold: float = Field(default=0.99, ge=0, le=1)
    system_prompt: str
    recommended_tools: list[str] = Field(default_factory=list)
    output_schema: dict[str, Any] | None = None
    params: dict[str, Any] = Field(default_factory=dict)  # generator / scorer knobs
    max_steps: int = Field(default=8, ge=1, le=50)
    timeout_s: float = Field(default=120.0, gt=0)

    @field_validator("id")
    @classmethod
    def _slug(cls, v: str) -> str:
        if not _SLUG.match(v):
            raise ValueError("id must be a lowercase slug like 'extract-invoice'")
        return v

    def eval_config(self) -> dict[str, Any]:
        """What the scorers need at evaluation time. Stored in ``task.metrics`` so scoring never
        depends on YAML files being present."""
        return {
            "primary": self.primary_metric,
            "pass_threshold": self.pass_threshold,
            "output_schema": self.output_schema,
            "params": self.params,
            "recommended_tools": self.recommended_tools,
            "system_prompt": self.system_prompt,
        }


def load_task_file(path: Path) -> TaskSpec:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a YAML mapping")
    return TaskSpec.model_validate(data)


def load_task_specs(directory: Path) -> list[TaskSpec]:
    """Load every ``*.yaml`` in ``directory``. Ids must be unique."""
    specs = [load_task_file(p) for p in sorted(directory.glob("*.yaml"))]
    ids = [s.id for s in specs]
    dupes = {i for i in ids if ids.count(i) > 1}
    if dupes:
        raise ValueError(f"duplicate task ids: {', '.join(sorted(dupes))}")
    return specs
