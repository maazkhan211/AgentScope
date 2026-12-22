"""A stand-in adapter worker speaking the real protocol, for tests."""

import json
import os
import sys
import time

print("@@AGENTSCOPE_READY@@", flush=True)
for line in sys.stdin:
    req = json.loads(line)
    prompt = req["case_input"]["prompt"]
    if prompt == "CRASH":
        sys.exit(3)
    if prompt == "HANG":
        time.sleep(60)
    if prompt == "FAIL":
        result = {"answer": "", "failed": "app said no", "steps": []}
    elif prompt == "ENV":
        result = {"answer": ",".join(sorted(k for k in os.environ if "SECRET" in k)), "steps": []}
    else:
        result = {
            "answer": f"echo:{prompt}|model={req['model']}|pid={os.getpid()}",
            "steps": [
                {"kind": "retrieval", "name": "search", "duration_ms": 5, "output": ["doc1"]},
                {
                    "kind": "llm_call",
                    "name": "gen",
                    "duration_ms": 7,
                    "tokens_in": 11,
                    "tokens_out": 3,
                },
                {"kind": "bogus-kind", "name": "x", "duration_ms": 1},
            ],
        }
    print("noise from the wrapped app", flush=True)  # must not break the protocol
    print("@@AGENTSCOPE_RESULT@@" + json.dumps(result), flush=True)
