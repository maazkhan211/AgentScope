"""Adapter for Multimodal-RAG (https://github.com/maazkhan211/Multimodal-RAG).

Native input: PDFs and scraped pages indexed as text, table and figure records, then a chat
question answered from the retrieved evidence.  Benchmark tasks give plain-text documents, so
only the app's *text* path is exercised (tables and figures are not): the adapter chunks each
document with the app's own ``chunk_text``, embeds with its ``embed_records`` (Ollama
nomic-embed-text), retrieves with the app's ``retrieve`` and answers with its
``generate_answer``.  The task prompt is passed verbatim as the question.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from _protocol import serve  # noqa: E402

_loaded: dict = {}


def preload() -> None:
    model = os.environ.get("AGENTSCOPE_MODEL")
    if model:
        os.environ["OLLAMA_CHAT_MODEL"] = model
    sys.path.insert(0, os.getcwd())
    import app  # the Streamlit module; importing it does not start the UI
    import common
    import local_models

    _loaded.update(app=app, common=common, local_models=local_models)


def handle(req, steps):
    common, app, local_models = _loaded["common"], _loaded["app"], _loaded["local_models"]
    question = req["case_input"]["prompt"]
    records = []
    for doc in req["case_input"].get("documents", []):
        for i, chunk in enumerate(common.chunk_text(doc["text"])):
            records.append(
                {
                    "id": f"{doc['id']}-{i}",
                    "modality": "text",
                    "page": None,
                    "url": doc["id"],
                    "content": chunk,
                    "image_path": None,
                }  # fmt: skip
            )
    steps.timed(
        "step",
        "embed_documents",
        lambda: common.embed_records(records),
        input={"records": len(records)},
    )
    evidence = steps.timed(
        "retrieval", "retrieve", lambda: app.retrieve(records, question, limit=6)
    )
    steps.items[-1]["output"] = [
        {"source": e["url"], "score": round(e["score"], 3)} for e in evidence
    ]
    answer = steps.timed(
        "llm_call", "generate_answer", lambda: local_models.generate_answer(question, evidence)
    )
    return {"answer": answer, "meta": {"text_path_only": True}}


if __name__ == "__main__":
    serve(handle, preload=preload)
