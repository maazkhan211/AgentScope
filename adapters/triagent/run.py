"""Adapter for triagent (https://github.com/maazkhan211/triagent): log triage agent.

Native input: a raw error log.  Native output: a triage report (severity, root-cause layer,
similar past incidents).  The task's prompt wraps the log in instructions, so the adapter hands
the app only the log (the text after "Log:"), exactly what a user would paste.  The report is
mapped to the task's {"severity", "layer"} JSON.  triagent is called through its public
``triage_log`` function with ``persist=False`` so benchmark logs never enter its knowledge base.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from _protocol import serve  # noqa: E402

_loaded: dict = {}


def preload() -> None:
    req_model = os.environ.get("AGENTSCOPE_MODEL")
    if req_model:
        os.environ["OLLAMA_CHAT_MODEL"] = req_model
    os.environ.setdefault("CHROMA_DB_DIR", "chroma_db_agentscope")
    sys.path.insert(0, os.getcwd())  # the checkout (the runner sets cwd to it)
    from triage_agent.triage import triage_log

    _loaded["triage_log"] = triage_log


def handle(req, steps):
    case = req["case_input"]
    prompt = case["prompt"]
    raw_log = prompt.split("Log:\n", 1)[1] if "Log:\n" in prompt else prompt
    report = steps.timed(
        "step", "triage_log", lambda: _loaded["triage_log"](raw_log, top_k=3, persist=False)
    )
    sev = report.severity
    layer = report.root_cause.layer if report.root_cause else "unknown"
    steps.items[-1]["output"] = {
        "severity": sev.severity,
        "source": sev.source,
        "reasoning": sev.reasoning,
        "layer": layer,
        "root_cause": report.root_cause.root_cause if report.root_cause else None,
        "similar_incidents": [
            {"id": m["log_id"], "error_type": m["error_type"], "similarity": m["similarity"]}
            for m in report.similar_incidents
        ],
    }
    return {
        "answer": json.dumps({"severity": sev.severity, "layer": layer}),
        "meta": {"severity_source": sev.source, "llm_root_cause": report.root_cause is not None},
    }


if __name__ == "__main__":
    serve(handle, preload=preload)
