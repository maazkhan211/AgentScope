# AgentScope

> Don't trust an AI agent's demo. Test it.

A free, open-source lab for running the same task through different AI agents and comparing
reliability, accuracy, latency and cost side by side, with full step-by-step traces.

**Status:** early development (milestones M0 foundations and M1 provider + runner done). See [SPEC.md](SPEC.md) for the full
plan and roadmap.

## Why it is free

- Benchmarks run on local models (Ollama) or free-tier APIs and are saved as static data.
- The public site is a static site reading that data, so it costs nothing to host.
- Live runs, if enabled, are bring-your-own-key. The owner never pays for anyone's LLM calls.

## Quick start (development)

Requires Python 3.11+.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"

cp .env.example .env          # optional; defaults work out of the box
alembic upgrade head          # create the SQLite database in ./data/
pytest                        # run the test suite
```

## Try it (milestone M1)

With [Ollama](https://ollama.com) running and a model pulled (`ollama pull qwen2.5:3b`):

```bash
agentscope run --model ollama/qwen2.5:3b --system "Answer with just the number." \
               --prompt "What is 6 times 7?"
```

```
run e13ae54e88a249099c6734fe135939f1
  model    ollama/qwen2.5:3b
  status   success
  latency  653 ms
  tokens   27 in / 3 out
  cost     $0.000000
  trace:
     0 step      answer (652 ms)
       1 llm_call  llm_call (652 ms)
  output:
    42
```

Inspect a stored run later with `agentscope show <run-id>`.

**Safety defaults:** runs time out after 120 s, and a model with a non-zero price is refused unless
you pass `--max-cost`. Hosted free-tier models (Groq, Gemini, OpenRouter) use your own key from
`.env`; keys are never logged or stored.

## Project layout

```
src/agentscope/
  core/       domain models (pydantic), enums, cost calculator, run limits
  providers/  Ollama + OpenAI-compatible adapters (Groq, Gemini, OpenRouter), retries
  agents/     agent interface and strategies (direct now; ReAct/graph in M2)
  runner/     async runner: timeouts, budgets, bounded concurrency, resume
  store/      SQLAlchemy ORM, views, catalog helpers, persistence of runs and traces
  tracing.py  span tree, token and cost accounting
  cli.py      `agentscope run` / `agentscope show`
migrations/  Alembic migrations
tests/       unit and integration tests
tasks/       task definitions (added from milestone M3)
web/         frontend (added from milestone M5)
```

## Development commands

| Task | Command |
|---|---|
| Tests with coverage | `pytest --cov` |
| Lint | `ruff check .` |
| Format check | `ruff format --check .` |
| Type check | `mypy` |
| Apply migrations | `alembic upgrade head` |
| New migration after changing `orm.py` | `alembic revision --autogenerate -m "describe change"` |

## License

Code: MIT. Published benchmark results and datasets: CC-BY-4.0 (see SPEC.md).
