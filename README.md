# AgentScope

> Don't trust an AI agent's demo. Test it.

A free, open-source lab for running the same task through different AI agents and comparing
reliability, accuracy, latency and cost side by side, with full step-by-step traces.

**Status:** early development (milestone M0: foundations). See [SPEC.md](SPEC.md) for the full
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

## Project layout

```
src/agentscope/
  core/    domain models (pydantic), enums, cost calculator
  store/   SQLAlchemy ORM, views, persistence of runs and traces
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
