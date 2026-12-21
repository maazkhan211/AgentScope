"""Record / replay of non-deterministic tool results.

Leaderboard runs use ``replay`` so the same question always gets the same tool result, even
though live APIs change. Modes:

* ``live``   -- always call the real tool (default; nothing is stored)
* ``record`` -- call the real tool and save the outcome
* ``replay`` -- never call the real tool; a missing entry is an error
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from collections.abc import Awaitable, Callable
from enum import StrEnum
from pathlib import Path
from typing import Any

from agentscope.tools.errors import ToolError

FORMAT_VERSION = 1


class CassetteMode(StrEnum):
    LIVE = "live"
    RECORD = "record"
    REPLAY = "replay"


class CassetteMiss(Exception):
    """Replay mode asked for a call that was never recorded."""


def call_key(tool_name: str, args: dict[str, Any]) -> str:
    canonical = json.dumps({"tool": tool_name, "args": args}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:32]


class CassetteStore:
    def __init__(self, path: Path, mode: CassetteMode = CassetteMode.LIVE) -> None:
        self._path = path
        self.mode = mode
        self._entries: dict[str, dict[str, Any]] = {}
        if mode is not CassetteMode.LIVE and path.exists():
            self._entries = self._load(path)

    @staticmethod
    def _load(path: Path) -> dict[str, dict[str, Any]]:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("version") != FORMAT_VERSION:
            raise ValueError(f"unsupported cassette version in {path}")
        entries = data.get("entries", {})
        if not isinstance(entries, dict):
            raise ValueError(f"malformed cassette {path}")
        return entries

    def _save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(
            {"version": FORMAT_VERSION, "entries": self._entries},
            indent=2,
            sort_keys=True,
            ensure_ascii=False,
        )
        # Write to a temp file then rename, so a crash never leaves a half-written cassette.
        fd, tmp = tempfile.mkstemp(dir=self._path.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(payload)
            os.replace(tmp, self._path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    async def run(
        self,
        tool_name: str,
        args: dict[str, Any],
        live_call: Callable[[], Awaitable[Any]],
    ) -> Any:
        if self.mode is CassetteMode.LIVE:
            return await live_call()

        key = call_key(tool_name, args)
        if self.mode is CassetteMode.REPLAY:
            entry = self._entries.get(key)
            if entry is None:
                raise CassetteMiss(
                    f"no recorded result for {tool_name}({json.dumps(args, sort_keys=True)}); "
                    "re-record the cassette to add it"
                )
            if entry.get("error") is not None:
                raise ToolError(str(entry["error"]))
            return entry.get("result")

        # RECORD
        try:
            result = await live_call()
        except ToolError as exc:
            self._entries[key] = {
                "tool": tool_name,
                "args": args,
                "result": None,
                "error": str(exc),
            }
            self._save()
            raise
        self._entries[key] = {"tool": tool_name, "args": args, "result": result, "error": None}
        self._save()
        return result
