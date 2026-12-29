# AgentScope

> Don't trust an AI agent's demo. Test it.

A free, open-source lab for running the same task through different AI agents and comparing
reliability, accuracy, latency and cost side by side, with full step-by-step traces.

**Try it live, no install needed: [agentscope-lab.netlify.app](https://agentscope-lab.netlify.app)** (start with the [Findings page](https://agentscope-lab.netlify.app/#/findings)).

[![A tour of the AgentScope website: the Findings page with charts, re-weighting the Reliability Score to re-rank the agents, a run's workflow graph with a replay slider, Prompt Lab comparing two prompts, a side-by-side replay of three agents on one case, and Break Lab](docs/demo.gif)](https://agentscope-lab.netlify.app)

**Status:** alpha, version 0.2.0. It has the harness, tasks and scoring, benchmarks, website, Break
mode, Prompt Lab, portfolio agents, failure dataset, badges, the CI action, a changelog between runs,
a workflow graph and replay slider on every run page, and a Findings page. Not built: a live "bring your own key" playground (it needs a server, which would end
the free, static design) and a scheduled weekly benchmark run. See [SPEC.md](SPEC.md) for the
roadmap and [CHANGELOG.md](CHANGELOG.md) for what changed.

## The website

**Live:** https://agentscope-lab.netlify.app

`web/` is a static React site (dark and light themes, keyboard accessible) that reads the exported
JSON: a Findings page, a leaderboard with confidence intervals, an Arena that replays the same case
through every agent, a run inspector with a workflow graph and replay slider, Break Lab, Prompt Lab,
a failure explorer, a changelog between runs, and the methodology.

```bash
cd web && npm ci && npm run dev      # http://localhost:5173
npm run build                         # static output in web/dist, deployable anywhere
```

## Why it is free

- Benchmarks run on local models (Ollama) or free-tier APIs and are saved as static data.
- The public site is a static site reading that data, so it costs nothing to host.
- Live runs, if enabled, are bring-your-own-key. The owner never pays for anyone's LLM calls.

## Quick start (development)

Requires Python 3.11+.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"      # includes the optional LangGraph extra

cp .env.example .env          # optional; defaults work out of the box
alembic upgrade head          # create the SQLite database in ./data/
pytest                        # run the test suite
```

## Try it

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

### Compare strategies side by side

Run one question through the direct, ReAct and LangGraph agents and compare them:

```bash
agentscope compare --model ollama/qwen2.5:3b \
  --prompt "What is the capital of Australia? Use the knowledge base." \
  --tools lookup_kb --doc paris.txt --doc tokyo.txt --doc canberra.txt
```

```
strategy  status   latency  tokens  tools  answer
--------  -------  -------  ------  -----  -------------------------------------
direct    success  2610 ms  44      0      The capital of Australia is Canberra.
react     success  5180 ms  528     1      Canberra is the capital of Australia.
graph     success  5099 ms  306     1      The capital of Australia is Canberra.
```

(Real output from a 3B local model. All three are correct, but the tool-using agents spent 7x to
12x more tokens. That kind of trade-off is what AgentScope exists to measure.)

### Tools

| Tool | What it does | Network |
|---|---|---|
| `calculator` | exact arithmetic via a safe parser (never `eval`) | none |
| `lookup_kb` | keyword search over documents you pass with `--doc` | none |
| `wikipedia_summary` | summary of an English Wikipedia article | allowlisted, SSRF-guarded |

Network tool results can be recorded and replayed (`--cassette-dir DIR --cassette-mode
record|replay`) so benchmark runs are reproducible even though live APIs change.

### Tasks and scoring

Five task types ship in `tasks/`, each with generated ground truth and deterministic scoring (no
LLM judge): invoice **extraction**, knowledge-base **QA** (including unanswerable questions that
must be declined), calculator **tool use**, length-limited **summaries** that must keep key facts,
and two-source **research** with citations.

```bash
agentscope tasks-load                         # generate datasets, register tasks
agentscope selfcheck                          # verify the scorers (oracle must score 1, garbage 0)
agentscope run-task --task tool-shopping-total --model ollama/qwen2.5:3b \
                    --strategy react --limit 5
```

Every run gets a `primary` score in [0, 1], secondary metrics, and, if it failed, one classified
failure (`invalid_json`, `wrong_tool`, `hallucination`, `refusal`, `loop_or_stall`, ...). A run
that never completed scores 0, so agents are not rewarded for timing out.

**Datasets are synthetic on purpose:** self-generated (CC0), exact ground truth, and fictional
entities so a model cannot answer from pretraining. They are a fair test of retrieval, format
discipline and abstention, not a substitute for public benchmarks, which are planned as additional
generators. The summarization task measures fact retention under a length limit, not prose quality.

**Safety defaults:** runs time out after 120 s, and a model with a non-zero price is refused unless
you pass `--max-cost`. Hosted free-tier models (Groq, Gemini, OpenRouter) use your own key from
`.env`; keys are never logged or stored.

## Portfolio agents

Run the owner's own projects as black-box agents next to baselines, labelled "own work":

```bash
python scripts/setup_adapters.py     # clone at pinned commits, create venvs (large: installs torch)
agentscope bench-run benchmarks/m9-portfolio-benchmark.yaml
agentscope bench-export --benchmark portfolio-v1 --portfolio
```

See the "Portfolio agents" section of `docs/METHODOLOGY.md` for the fairness rules.

## Test your own agent in CI

`agentscope ci-run` and the GitHub Action in `action/` run your agent on fixed test cases and fail
the build if its quality drops below a committed baseline. See [docs/CI.md](docs/CI.md). Badges for
benchmarked agents are generated at export time and listed on the site's Badges page.

## Failure dataset

`dataset/failures.jsonl` holds 627 labelled agent failures (CC BY 4.0), with a dataset card in
`dataset/README.md`. Browse them on the site's Failure Explorer page. Rebuild with:

```bash
agentscope failures-export \
  --source "sqlite:///data/benchmark.db#first-local-benchmark" \
  --source "sqlite:///data/benchmark.db#break-lab-v1" \
  --source "sqlite:///data/portfolio.db#portfolio-v1"
```

## Benchmarks

A benchmark is a YAML file (models x agents x tasks, `k` repetitions per case). It is resumable
and free-only, and it writes static JSON for the website. How the numbers are computed, and what
they cannot tell you, is in [docs/METHODOLOGY.md](docs/METHODOLOGY.md).

```bash
agentscope bench-run benchmarks/m4-first-benchmark.yaml --dry-run   # show the plan
agentscope bench-run benchmarks/m4-first-benchmark.yaml --max-minutes 60   # stop cleanly, resume later
agentscope bench-status
agentscope bench-run benchmarks/m8-break-benchmark.yaml          # Break mode: perturbed inputs
agentscope bench-export --benchmark break-lab-v1 --break --out web/public/data
agentscope bench-export --benchmark first-local-benchmark --out web/public/data
```

## Project layout

```
src/agentscope/
  core/       domain models (pydantic), enums, cost calculator, run limits
  providers/  Ollama + OpenAI-compatible adapters (Groq, Gemini, OpenRouter), retries
  agents/     direct, ReAct and LangGraph strategies, JSON parsing, failure types
  tools/      calculator, lookup_kb, wikipedia_summary; registry, SSRF guard, cassettes
  runner/     async runner: timeouts, budgets, bounded concurrency, resume
  store/      SQLAlchemy ORM, views, catalog helpers, persistence of runs and traces
  tracing.py  span tree, token and cost accounting
  tasks/      task specs, seeded dataset generators, loader
  evaluators/ deterministic scorers, failure classifier, canaries, persistence
  perturb/    deterministic input perturbations for Break mode
  benchmark/  config, planner, resumable executor, consistency, bootstrap CIs, reliability, export
  cli.py      run, compare, show, tasks-load, tasks-list, run-task, eval, selfcheck, bench-run, bench-export, bench-status
migrations/  Alembic migrations
tests/       unit and integration tests
tasks/       task definitions (YAML)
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
