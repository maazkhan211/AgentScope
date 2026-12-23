"""Run someone else's agent (a separate repository) as a benchmarked agent.

How it works
------------
The third-party code is checked out at a pinned commit with its own virtualenv
(``scripts/setup_adapters.py``). An *adapter* is a small script in this repository
(``adapters/<name>/run.py``) that maps the task input to the app's native input, calls the app's
own functions, and prints one JSON result. AgentScope starts it as a subprocess, so:

* the third-party dependencies never enter this project's environment,
* the third-party code is never modified,
* a crash or hang in it cannot take the benchmark down (timeouts kill the process), and
* it receives a minimal environment: no API keys or other secrets leak into it.

Each adapter is a long-lived worker (started once, warmed up, then asked one case at a time), so
imports and model loading are not counted in per-run latency, as in a running app.

The adapter reports the steps it observed (model calls, retrievals); they are recorded in the
trace but are *reported* by the adapter, not measured by AgentScope, and the UI says so.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from agentscope.agents.base import AgentContext, AgentFailure
from agentscope.core.enums import FailureCategory, SpanKind

ROOT = Path(__file__).resolve().parents[3]
RESULT_MARKER = "@@AGENTSCOPE_RESULT@@"
READY_MARKER = "@@AGENTSCOPE_READY@@"
STARTUP_TIMEOUT_S = 600.0  # first start may download an embedding model
MAX_OUTPUT_CHARS = 200_000
_ENV_ALLOWLIST = (
    "PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR", "HOME", "USERPROFILE",
    "APPDATA", "LOCALAPPDATA", "OLLAMA_HOST", "LANG", "LC_ALL",
)  # fmt: skip


@dataclass(frozen=True)
class AdapterSpec:
    name: str
    command: list[str]
    cwd: Path
    tasks: list[str]
    fixed_model: str | None  # the app hard-codes its model; anything else would be mislabelled
    commit: str
    # Names of environment variables to forward to the worker. Empty for the bundled adapters
    # (they get no secrets); set explicitly by `agentscope ci-run --pass-env`.
    env_pass: tuple[str, ...] = ()


# Adapters registered at run time (the CI command), consulted before the bundled registry.
_ADHOC: dict[str, AdapterSpec] = {}


def register_adhoc(spec: AdapterSpec) -> None:
    """Make ``spec`` usable by name in a benchmark config for the rest of this process."""
    if spec.name in _bundled_registry():
        raise ValueError(f"{spec.name!r} is the name of a bundled adapter; pick another name")
    _ADHOC[spec.name] = spec


def clear_adhoc() -> None:
    _ADHOC.clear()


def _bundled_registry() -> dict[str, dict[str, Any]]:
    """The portfolio adapters shipped in the repository checkout.

    A pip-installed copy has no checkout beside it, so there are none: only adapters registered
    at run time (``ci-run``) exist then.
    """
    path = ROOT / "adapters" / "registry.json"
    if not path.is_file():
        return {}
    data: dict[str, dict[str, Any]] = json.loads(path.read_text(encoding="utf-8"))
    return data


def registry() -> dict[str, dict[str, Any]]:
    """Bundled adapters plus any registered at run time, in the registry.json entry shape."""
    data = _bundled_registry()
    for name, spec in _ADHOC.items():
        data[name] = {
            "tasks": list(spec.tasks),
            "fixed_model": spec.fixed_model,
            "commit": spec.commit,
        }
    return data


def venv_python(name: str) -> Path:
    base = ROOT / ".adapter-venvs" / name
    return base / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")


def resolve_adapter(name: str) -> AdapterSpec:
    if name in _ADHOC:
        return _ADHOC[name]
    try:
        spec = registry()[name]
    except KeyError:
        raise ValueError(
            f"unknown adapter {name!r}; known: {', '.join(sorted(registry()))}"
        ) from None
    py = venv_python(name)
    repo = ROOT / "external" / name
    if not py.exists() or not repo.exists():
        raise AgentFailure(
            FailureCategory.OTHER,
            f"adapter {name!r} is not set up; run: python scripts/setup_adapters.py {name}",
        )
    return AdapterSpec(
        name=name,
        command=[str(py), str(ROOT / "adapters" / name / "run.py")],
        cwd=repo,
        tasks=list(spec["tasks"]),
        fixed_model=spec.get("fixed_model"),
        commit=spec["commit"],
    )


def parse_result(line: str) -> dict[str, Any]:
    """The adapter's JSON result line (after the marker)."""
    try:
        result = json.loads(line[len(RESULT_MARKER) :])
    except json.JSONDecodeError as exc:
        raise AgentFailure(FailureCategory.OTHER, f"adapter result is not JSON: {exc}") from exc
    if not isinstance(result, dict) or not isinstance(result.get("answer"), str):
        raise AgentFailure(FailureCategory.OTHER, "adapter result has no 'answer' string")
    return result


def _safe_env(extra: dict[str, str]) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k in _ENV_ALLOWLIST}
    env.update({"PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1", **extra})
    return env


class _Worker:
    def __init__(self, spec: AdapterSpec, model: str) -> None:
        self.spec, self.model = spec, model
        self.proc: asyncio.subprocess.Process | None = None
        self.lock = asyncio.Lock()
        self._log = tempfile.TemporaryFile()  # noqa: SIM115 (closed in stop())

    async def start(self) -> None:
        self.proc = await asyncio.create_subprocess_exec(
            *self.spec.command,
            cwd=str(self.spec.cwd),
            env=_safe_env(
                {
                    "AGENTSCOPE_MODEL": self.model,
                    **{k: os.environ[k] for k in self.spec.env_pass if k in os.environ},
                }
            ),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=self._log,
            limit=64 * 1024 * 1024,
        )
        try:
            await asyncio.wait_for(self._read_until(READY_MARKER), STARTUP_TIMEOUT_S)
        except BaseException:
            await self.stop()
            raise

    def _stderr_tail(self) -> str:
        self._log.seek(0)
        lines = self._log.read().decode("utf-8", "replace").strip().splitlines()[-3:]
        return " | ".join(lines)

    async def _read_until(self, marker: str) -> str:
        assert self.proc is not None and self.proc.stdout is not None
        while True:
            raw = await self.proc.stdout.readline()
            if not raw:
                raise AgentFailure(
                    FailureCategory.OTHER,
                    f"adapter exited unexpectedly: {self._stderr_tail()}"[:500],
                )
            line = raw.decode("utf-8", "replace").rstrip("\r\n")
            if line.startswith(marker):
                return line

    async def ask(self, request: dict[str, Any]) -> dict[str, Any]:
        async with self.lock:
            assert self.proc is not None and self.proc.stdin is not None
            self.proc.stdin.write((json.dumps(request) + "\n").encode("utf-8"))
            await self.proc.stdin.drain()
            return parse_result(await self._read_until(RESULT_MARKER))

    @property
    def alive(self) -> bool:
        return self.proc is not None and self.proc.returncode is None

    async def stop(self) -> None:
        if self.proc is not None and self.proc.returncode is None:
            self.proc.kill()
            await self.proc.wait()
        self._log.close()


_POOL: dict[tuple[str, str], _Worker] = {}


async def get_worker(name: str, model: str) -> _Worker:
    key = (name, model)
    worker = _POOL.get(key)
    if worker is None or not worker.alive:
        worker = _Worker(resolve_adapter(name), model)
        await worker.start()
        _POOL[key] = worker
    return worker


async def prewarm(name: str, model: str) -> None:
    """Start an adapter ahead of time so its slow start-up is outside any run's timeout."""
    await get_worker(name, model)


async def shutdown_workers() -> None:
    workers = list(_POOL.values())
    _POOL.clear()
    for w in workers:
        await w.stop()


_KINDS = {k.value: k for k in SpanKind}


class ExternalAgent:
    def __init__(self, system_prompt: str, config: dict[str, Any] | None = None) -> None:
        config = config or {}
        self._name = str(config.get("adapter", ""))
        self._task = str(config.get("task", ""))
        if not self._name:
            raise ValueError("an external agent needs config['adapter']")

    async def run(self, ctx: AgentContext) -> str:
        spec = resolve_adapter(self._name)
        if spec.fixed_model and f"ollama/{ctx.model_name}" != spec.fixed_model:
            raise AgentFailure(
                FailureCategory.OTHER,
                f"{self._name} always uses {spec.fixed_model}; refusing to label a run "
                f"with model {ctx.model_name!r}",
            )
        started_at = datetime.now(UTC)
        worker = await get_worker(self._name, ctx.model_name)
        try:
            result = await worker.ask(
                {"task": self._task, "case_input": ctx.case_input, "model": ctx.model_name}
            )
        except BaseException:
            # Timed out, cancelled or crashed: the app may be mid-request, so never reuse it.
            _POOL.pop((self._name, ctx.model_name), None)
            await asyncio.shield(worker.stop())
            raise

        with ctx.trace.step(f"external:{self._name}", input={"task": self._task}):
            cursor = started_at
            for step in result.get("steps") or []:
                dur = int(step.get("duration_ms") or 0)
                ctx.trace.record_external(
                    kind=_KINDS.get(str(step.get("kind")), SpanKind.STEP),
                    name=str(step.get("name") or "step")[:100],
                    input=step.get("input"),
                    output=step.get("output"),
                    started_at=cursor,
                    duration_ms=dur,
                    input_tokens=step.get("tokens_in"),
                    output_tokens=step.get("tokens_out"),
                    error=step.get("error"),
                )
                cursor += timedelta(milliseconds=dur)
        if result.get("failed"):
            raise AgentFailure(FailureCategory.OTHER, str(result["failed"])[:300])
        return str(result["answer"])
