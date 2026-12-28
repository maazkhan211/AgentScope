# Test your own agent in CI

`agentscope ci-run` (and the GitHub Action built on it) runs **your** agent on a fixed, seeded set
of generated test cases, scores it with the same deterministic scorers as the website, and fails
the build when its quality drops below a baseline you keep in your repository.

It needs no API keys of its own and sends nothing anywhere. If your agent calls a hosted model,
that is between your agent and its provider.

## 1. Make your agent a worker

Any program that speaks a one-line-per-request JSON protocol works. In Python:

```python
from agentscope.adapters.sdk import serve


def handle(request, steps):
    # request = {"task": "extract-invoice", "case_input": {"prompt": "..."}, "model": "..."}
    return {"answer": my_agent(request["case_input"]["prompt"])}


if __name__ == "__main__":
    serve(handle)
```

`examples/ci-agent/agent.py` is a complete, model-free example. In another language, read one JSON
line from stdin per request, print `@@AGENTSCOPE_READY@@` once at start-up, and answer each request
with a line `@@AGENTSCOPE_RESULT@@{"answer": "..."}`. If you raise an error or print
`{"answer": "", "failed": "why"}`, that run counts as a failure of your agent.

## 2. Create a baseline once

```bash
pip install agentscope            # or: pip install /path/to/AgentScope
agentscope ci-run --agent-cmd "python agent.py" --tasks extract-invoice --cases 10 \
    --baseline agentscope-baseline.json --update-baseline
git add agentscope-baseline.json
```

The baseline holds the scores and the settings they depend on (tasks, cases, repetitions, seed and a
fingerprint of the exact cases). It has no timestamps, so re-creating it gives the same file.

## 3. Check on every pull request

```yaml
- uses: actions/checkout@v4
- uses: maazkhan211/AgentScope/action@v0.2.0   # pin a release; @main is the moving development version
  with:
    agent-cmd: python agent.py
    tasks: extract-invoice,qa-knowledge-base
    baseline: agentscope-baseline.json
    max-drop: "0.05"
```

The job fails if overall quality falls by more than `max-drop` (default 0.05). `min-score` adds an
absolute floor. Results appear in the job summary, and the action sets the outputs `score`,
`baseline`, `drop` and `passed`. `badge-path` writes an SVG badge of the quality score.

Exit codes: `0` passed, `1` quality regressed, `2` the check could not run (bad settings, agent
would not start, or a baseline made with different settings, which is refused instead of compared).

## Reading the result honestly

- **Noise.** The cases are fixed, so a change in score comes from your agent. But if your agent is
  itself random, the score moves a little between runs. The report says when the baseline falls
  inside the new score's 95% interval, meaning the drop may be noise. Raise `cases` or
  `repetitions`, or lower your agent's temperature, to tighten it.
- **Scope.** The built-in tasks are synthetic (extraction, Q&A over documents, tool use,
  summaries, triage). A pass means your agent did not get worse on them. It does not mean your agent
  is good on your own data.
- **`python` means the interpreter running `ci-run`.** The worker starts with a minimal
  environment, so a bare `python` on `PATH` could be a different one.

## Secrets

Your agent gets **no** environment variables except a few needed to run (`PATH`, `HOME`, temp
directories, `OLLAMA_HOST`). To hand it an API key, name it explicitly:
`pass-env: OPENAI_API_KEY` (or `--pass-env OPENAI_API_KEY`). Only do this on trusted events. A pull
request from a fork can change `agent.py`, so never expose secrets to it. All action inputs reach
the script through environment variables, never through the script text, so a crafted input cannot
inject shell commands.

## Badges

`bench-export` writes a badge per agent and metric under `web/public/data/badges/` (static SVG, one
file each, with an index). Agents that did not run every task get none, because a score over fewer
tasks is not comparable. The site's Badges page builds the Markdown and HTML snippets. Every badge
colour passes the WCAG AA contrast ratio for white text, which a test checks.
