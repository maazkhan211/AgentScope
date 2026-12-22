"""Adapter for Agentic-RAG (https://github.com/maazkhan211/Agentic-RAG), its local backend.

Native input: documents in a Chroma store plus a chat question.  The adapter builds a fresh
store from the case's documents (as ``backend/ingest.py`` would from files), then asks the app's
``LocalAgent`` the task's prompt verbatim.

The app calls Ollama with a hard-coded model (llama3.1) and a 10 second timeout, and silently
swaps in an extractive "Local document synthesis" when that fails. That text is not a generated
answer, so such a run is reported as failed rather than scored on text the model never wrote.
Timing shims wrap two methods only to measure them; behaviour is unchanged.
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from _protocol import serve  # noqa: E402

FALLBACK_MARKERS = ("Local document synthesis", "Hello! I am your local Agentic RAG assistant")
_loaded: dict = {}


def preload() -> None:
    sys.path.insert(0, os.getcwd())
    from backend.agent import LocalAgent
    from backend.rag_pipeline import LocalRAGPipeline

    _loaded.update(agent=LocalAgent, pipeline=LocalRAGPipeline)
    pipe = LocalRAGPipeline(persist_directory=tempfile.mkdtemp(prefix="as_warm_"))
    pipe._get_encoder()  # load the embedding model once, outside any measured run


def handle(req, steps):
    case = req["case_input"]
    docs = [
        {"id": d["id"], "text": d["text"], "metadata": {"source": d["id"]}}
        for d in case.get("documents", [])
    ]
    pipe = _loaded["pipeline"](persist_directory=tempfile.mkdtemp(prefix="as_kb_"))
    steps.timed(
        "step", "ingest_documents", lambda: pipe.ingest_documents(docs), input={"n": len(docs)}
    )

    llm_calls: list[float] = []
    original_ask, original_search = pipe.ask_llm, pipe.search

    def timed_ask(*a, **k):
        t0 = time.perf_counter()
        try:
            return original_ask(*a, **k)
        finally:
            llm_calls.append(time.perf_counter() - t0)

    retrievals: list[list[str]] = []

    def timed_search(*a, **k):
        res = original_search(*a, **k)
        retrievals.append([d.get("metadata", {}).get("source", "?") for d in res])
        return res

    pipe.ask_llm, pipe.search = timed_ask, timed_search
    result = steps.timed(
        "step", "agent.answer", lambda: _loaded["agent"](pipe).answer(case["prompt"])
    )
    answer = str(result.get("answer", ""))
    steps.items[-1]["output"] = {
        "used_retrieval": result.get("used_retrieval"),
        "retrieved": retrievals,
        "llm_seconds": [round(x, 2) for x in llm_calls],
    }
    fell_back = any(m in answer for m in FALLBACK_MARKERS)
    out = {"answer": answer, "meta": {"fell_back": fell_back}}
    if fell_back:
        out["failed"] = (
            "the app's LLM call failed or timed out (its 10 s limit) and it returned an "
            "extractive fallback instead of a generated answer"
        )
    return out


if __name__ == "__main__":
    serve(handle, preload=preload)
