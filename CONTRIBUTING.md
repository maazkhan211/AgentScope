# Contributing to AgentScope

Thanks for helping. The project is early, so the best contributions right now are bug reports,
test cases, and task ideas.

## Setup

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
alembic upgrade head
pytest
```

## Before opening a pull request

- `ruff check .` and `ruff format --check .` pass
- `mypy` passes
- `pytest --cov` passes (coverage gate: 80%)
- If you changed `src/agentscope/store/orm.py`, add a migration:
  `alembic revision --autogenerate -m "what changed"`, then review the generated file. The test
  `tests/test_migrations.py` fails if the ORM and migrations diverge.

## Ground rules

- **Free by default.** No change may require a paid service or an owner-paid API key.
- **Never commit secrets.** `.env` is gitignored; use `.env.example` for new settings.
- **Honest benchmarks.** Results must be reproducible: fixed tasks, recorded seeds, published
  method. Do not tune a task to favor a particular agent.
- **Datasets:** record the source and license for every dataset you add. Do not add data whose
  license forbids redistribution.

## Adding a task (from milestone M3)

Tasks are YAML files in `tasks/`. See SPEC.md section 13 for the format.
