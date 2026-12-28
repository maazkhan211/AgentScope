"""Benchmark definition (YAML in ``benchmarks/``)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from agentscope.core.enums import Split

_SLUG = re.compile(r"^[a-z0-9][a-z0-9+._-]{0,40}$")
_MODEL = re.compile(r"^[a-z0-9_-]+/.+$")


class AgentSpec(BaseModel):
    """One agent configuration to benchmark. ``label`` is its public name on the leaderboard."""

    model_config = ConfigDict(extra="forbid")

    label: str
    strategy: Literal["direct", "react", "graph", "external"]
    adapter: str | None = None  # for strategy "external": a name from adapters/registry.json
    models: list[str] | None = None  # restrict to some of the benchmark's models
    tools: Literal["auto"] | list[str] = Field(default_factory=list)  # auto = task's recommended
    inline_documents: bool = False  # paste documents into the prompt (long-context baseline)
    temperature: float = Field(default=0.5, ge=0, le=2)
    tasks: list[str] | None = None  # restrict to some tasks; None = all benchmark tasks
    # Prompt Lab: a variant adds text to the task's system prompt and is compared with the base
    # agent it names. A mapping gives different text per task and limits the agent to those tasks.
    variant_of: str | None = None
    system_prompt_append: str | dict[str, str] | None = None

    @model_validator(mode="after")
    def _variant_fields_go_together(self) -> AgentSpec:
        if (self.variant_of is None) != (self.system_prompt_append is None):
            raise ValueError("'variant_of' and 'system_prompt_append' must be given together")
        if self.variant_of == self.label:
            raise ValueError("an agent cannot be a variant of itself")
        if self.strategy == "external" and self.variant_of is not None:
            raise ValueError("an external agent has its own prompt; it cannot be a prompt variant")
        texts = (
            self.system_prompt_append.values()
            if isinstance(self.system_prompt_append, dict)
            else [self.system_prompt_append]
        )
        if self.system_prompt_append is not None and not all(
            isinstance(t, str) and t.strip() for t in texts
        ):
            raise ValueError("'system_prompt_append' text must not be empty")
        return self

    def appended_prompt(self, task_id: str) -> str | None:
        """The text this variant adds for ``task_id`` (``None``: add nothing, or not a variant)."""
        if isinstance(self.system_prompt_append, dict):
            return self.system_prompt_append.get(task_id)
        return self.system_prompt_append

    @model_validator(mode="after")
    def _adapter_matches_strategy(self) -> AgentSpec:
        if (self.strategy == "external") != (self.adapter is not None):
            raise ValueError(
                "'adapter' is required for, and only allowed with, strategy 'external'"
            )
        if self.adapter is not None:
            from agentscope.adapters.external import registry

            known = registry()
            if self.adapter not in known:
                raise ValueError(f"unknown adapter {self.adapter!r}; known: {sorted(known)}")
        return self

    @field_validator("label")
    @classmethod
    def _label(cls, v: str) -> str:
        if not _SLUG.match(v):
            raise ValueError("label must be a short slug like 'react' or 'direct+inline'")
        return v


class LimitsSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    timeout_s: float = Field(default=120.0, gt=0)
    max_steps: int = Field(default=8, ge=1, le=50)
    max_output_tokens: int = Field(default=512, ge=16, le=8192)


class BenchmarkConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    description: str = ""
    seed: int = 1
    split: Split = Split.TEST
    cases_per_task: int = Field(default=5, ge=1, le=500)
    repetitions: int = Field(default=3, ge=1, le=20)
    tasks: Literal["all"] | list[str] = "all"
    models: list[str] = Field(min_length=1)
    agents: list[AgentSpec] = Field(min_length=1)
    limits: LimitsSpec = Field(default_factory=LimitsSpec)
    # Break mode: ids like 'typo_noise@2'. The unperturbed baseline is always included.
    perturbations: list[str] = Field(default_factory=list)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        if not _SLUG.match(v):
            raise ValueError("name must be a short slug like 'm4-first-benchmark'")
        return v

    @field_validator("perturbations")
    @classmethod
    def _perturbations(cls, v: list[str]) -> list[str]:
        from agentscope.perturb import parse_perturbation_id

        for pid in v:
            parse_perturbation_id(pid)
        if len(set(v)) != len(v):
            raise ValueError("duplicate perturbations")
        return v

    @field_validator("models")
    @classmethod
    def _models(cls, v: list[str]) -> list[str]:
        bad = [m for m in v if not _MODEL.match(m)]
        if bad:
            raise ValueError(f"models must look like '<provider>/<model>': {bad}")
        if len(set(v)) != len(v):
            raise ValueError("duplicate models")
        return v

    @model_validator(mode="after")
    def _agent_models_are_benchmark_models(self) -> BenchmarkConfig:
        for a in self.agents:
            extra = set(a.models or []) - set(self.models)
            if extra:
                raise ValueError(f"agent {a.label!r} uses models not in 'models': {sorted(extra)}")
        return self

    @model_validator(mode="after")
    def _unique_labels(self) -> BenchmarkConfig:
        labels = [a.label for a in self.agents]
        if len(set(labels)) != len(labels):
            raise ValueError("agent labels must be unique")
        return self

    @model_validator(mode="after")
    def _variants_name_a_plain_base(self) -> BenchmarkConfig:
        by_label = {a.label: a for a in self.agents}
        for a in self.agents:
            if a.variant_of is None:
                continue
            base = by_label.get(a.variant_of)
            if base is None:
                raise ValueError(
                    f"agent {a.label!r} is a variant of unknown agent {a.variant_of!r}"
                )
            if base.variant_of is not None:
                raise ValueError(
                    f"{a.label!r}: a variant's base must be a plain agent, not a variant"
                )
            if base.strategy != a.strategy or base.temperature != a.temperature:
                raise ValueError(
                    f"{a.label!r} must use the same strategy and temperature as {base.label!r}, "
                    "so that only the prompt differs"
                )
        return self


def load_benchmark_config(path: Path) -> BenchmarkConfig:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a YAML mapping")
    return BenchmarkConfig.model_validate(data)
