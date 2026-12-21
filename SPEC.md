# AgentScope — Development Specification

> A free, open-source lab where anyone can run the same task through different AI agents, watch each one work step by step, and compare reliability, accuracy, latency and cost side by side.

| | |
|---|---|
| **Status** | Spec v1.0 |
| **Owner** | Maaz Rehman |
| **Goal** | Public portfolio project, free for everyone, **$0 to build, host and run** |
| **License** | MIT (code), CC-BY-4.0 (published benchmark results) |

---

## 1. Vision and principles

**One-line pitch:** "Don't trust an AI agent's demo. Test it."

**Principles**
1. **$0 by design.** Every default component is free. Paid models are optional and always paid for by the visitor (bring-your-own-key), never by the owner.
2. **Reproducible, not vibes.** Every number on the leaderboard comes from a fixed task set, ground-truth answers, multiple repetitions and a published method.
3. **Show the work.** Every run is a trace: steps, tool calls, tokens, time, failures.
4. **Static-first.** The public site must work with no backend running. Live features are an enhancement.
5. **Small and finishable.** Ship v1 in about 2 weeks. Depth comes later.

**Non-goals:** user accounts, a marketplace, fine-tuning, a general-purpose chat product, anything that stores personal data.

---

## 2. Users and key flows

| Persona | Wants | Flow |
|---|---|---|
| Recruiter / viewer | Understand the project in 60 seconds | Landing page, animated demo, leaderboard, "Compare" page |
| Developer | Know which agent setup is more reliable | Pick a task, pick two agents, run, read the diff report |
| Researcher | Reproduce and cite results | Methodology page, dataset and results download, CLI |
| Contributor | Add a task or an agent | Read `CONTRIBUTING.md`, open a PR with a YAML task file |

**Hero flow (Side-by-Side Arena):**
1. Visitor picks a task (e.g. "Extract invoice fields to JSON").
2. Visitor picks Agent A and Agent B (model + strategy + prompt version).
3. Both run in parallel. Trace graphs animate live (or replay from cache).
4. A verdict panel shows: correctness, completion, latency, tokens, cost, failure reason, and a step-level diff.
5. "Share" produces a permalink with a public report card and a social preview image.

---

## 3. Feature list

### 3.1 MVP (v1)
- **Task library** with 5 task types (see section 6) and ground truth.
- **Agent configurations:** model plus strategy (direct prompt, ReAct tool loop, LangGraph plan-and-execute workflow) plus prompt version.
- **Runner** that executes (case x agent x repetition) and records traces.
- **Trace capture:** spans, tool calls (name, args, result, error), token counts, latency, cost.
- **Scoring:** deterministic metrics plus an optional LLM judge (section 7).
- **Side-by-side comparison page** with a step diff.
- **Results dashboard:** quality, latency, cost and pass rate by model and task.
- **Public leaderboard** from pre-computed benchmark runs.
- **Methodology page** and CSV/JSON export.

### 3.2 v2
- Interactive **workflow graph** (nodes = agents/tools, edges = handoffs, with metrics on hover).
- **Prompt version comparison:** the same agent with prompt v1 vs v2, with a statistical significance note.
- **Failure analysis:** automatic failure taxonomy, grouped failure clusters and a "worst runs" explorer.
- **Bring-your-own-key** live playground for hosted providers.
- **Run replay:** scrub through a run step by step.
- **Regression mode:** a CLI/GitHub Action that fails CI if an agent's score drops.

### 3.3 v3
- Community-submitted tasks and agents through PRs, auto-validated in CI.

### 3.4 Signature features (committed scope)
These nine features are part of the plan, not stretch goals. Each has a milestone in section 14.

| # | Feature | What it is | Free-cost note |
|---|---|---|---|
| S1 | **Adjustable Reliability Score** | Sliders for quality / completion / consistency / failure-severity weights; rankings reorder live, and weights are encoded in the URL so a custom ranking can be shared | Pure client-side math over exported data |
| S2 | **Pareto efficiency frontier** | Scatter of quality vs cost (or latency), frontier highlighted, hover to see the config, toggle axes | Static data, Recharts/visx |
| S3 | **Break-the-agent mode** | Visitor applies perturbations (typos, missing fields, noise, reordered docs, prompt-injection snippet, truncated input) and sees a robustness curve per agent | Perturbations are pre-run in the benchmark, so replay is free; live perturbation only with a local model or BYOK |
| S4 | **Consistency score** | Same agent, same case, k repeats; report agreement and spread. Shown on every agent card and in the Reliability Score | Computed from the k=3 repeats already in the plan |
| S5 | **Public failure-taxonomy dataset** | Labeled failures (category, step, detail) published as CC-BY JSONL/Parquet with a dataset card on Hugging Face | Hugging Face datasets hosting is free |
| S6 | **Embeddable badge + GitHub Action** | `agentscope-action` runs a user's agent against a task pack in CI and fails on regression; shields-style SVG badge `AgentScope reliability: 87%` | Action runs on the user's own free CI minutes; badges are static SVG files |
| S7 | **Weekly auto-benchmark** | Scheduled GitHub Action runs a small hosted-API/free-tier slice, regenerates exports, commits a "what changed this week" changelog | Free for public repos; keep the slice small to stay inside free-tier API limits |
| S8 | **Write-up / findings page** | A `/findings` page and a blog post with real, quantified results and charts | Time only |
| S9 | **Cross-linked portfolio agents** | triagent, Agentic-RAG and Multimodal-RAG wrapped as benchmarkable agents via a small adapter interface | Reuses your existing repos |

**Perturbation catalogue (S3):** `typo_noise`, `drop_field`, `shuffle_docs`, `add_distractor_doc`, `truncate_input`, `inject_instruction` (prompt injection inside a document), `language_switch`. Each has a severity level 1 to 3. The robustness score for an agent is its quality at severity N divided by its quality at severity 0.

---

## 4. Architecture

### 4.1 The $0 architecture (key decision)

Running live LLM inference for the public costs money or needs a GPU. So the system has **two decoupled halves**:

```
 ┌──────────────────────────── YOUR MACHINE / GitHub Actions ───────────────────────────┐
 │  Benchmark Runner (Python)  ──►  SQLite (agentscope.db)  ──►  Export job             │
 │   Ollama / free-tier APIs         traces, scores                (static JSON + Parquet)│
 └───────────────────────────────────────────────────────────────────────┬──────────────┘
                                                                           │ git push / release asset
                                                                           ▼
 ┌────────────────────────── FREE STATIC HOSTING (Cloudflare Pages) ─────────────────────┐
 │  Next.js/Vite static site  ◄── reads /data/*.json (leaderboard, runs, traces)          │
 │  Arena replays cached runs instantly. No server needed.                                │
 └───────────────────────────────────────────────────────────────────────┬────────────────┘
                                                                           │ optional, only if user supplies a key
                                                                           ▼
 ┌──────────────────── OPTIONAL LIVE API (Hugging Face Space or Oracle Free VM) ─────────┐
 │  FastAPI + LangGraph + SQLite   rate-limited, BYOK, no owner-paid LLM calls            │
 └────────────────────────────────────────────────────────────────────────────────────────┘
```

**Result:** the public site is a static site plus data files. It costs nothing, cannot be overloaded, and cannot run up an LLM bill. The live API is a bonus that you can switch off without breaking anything.

### 4.2 Components

| Component | Responsibility | Tech |
|---|---|---|
| `core` | Domain models, trace schema, cost calculator | Python 3.11, Pydantic v2 |
| `runner` | Executes cases x agents x repeats, async, resumable | asyncio, httpx |
| `agents` | Strategy implementations | LangGraph, plain Python |
| `providers` | Unified LLM interface (Ollama, Groq, Gemini, OpenRouter, OpenAI-compatible) | OpenAI-compatible client |
| `tools` | Sandboxed tools for tasks (search, calculator, HTTP) | Python, allowlisted |
| `evaluators` | Deterministic metrics, LLM judge, failure classifier | DeepEval, custom |
| `store` | Persistence | SQLAlchemy 2 + SQLite (Postgres-compatible) |
| `exporter` | Builds static JSON/Parquet for the site | Python |
| `api` | Live endpoints (optional) | FastAPI |
| `web` | UI | Vite + React + TypeScript |
| `cli` | `agentscope run`, `export`, `compare` | Typer |

### 4.3 Technology decisions and substitutions

| Original idea | Decision | Why |
|---|---|---|
| PostgreSQL | **SQLite** (v1), SQLAlchemy keeps Postgres-ready. Optional Neon/Supabase free tier later | Zero setup, single file, ships in the repo |
| Redis | **Dropped.** In-process asyncio queue; `arq` only if needed | One less service to host |
| Langfuse | **Own lightweight tracer**, with an optional OpenTelemetry/Langfuse exporter | Shows more engineering skill, with nothing extra to host |
| DeepEval | **Kept** for LLM-judge metrics (faithfulness, answer relevancy) with a local judge model | Standard in the industry; supports custom judges |
| Docker | **Kept**: `docker compose up` for the whole stack | One-command install |
| LangGraph | **Kept** for the workflow strategy | Widely used for agent graphs |

### 4.4 Tracing model

Each run is a tree of **spans**: `run` → `step` → (`llm_call` | `tool_call` | `retrieval` | `evaluation`). Every span stores start/end time, input, output, tokens, cost, status and error. This maps cleanly to OpenTelemetry, so exporting to Langfuse or other tools later is a small adapter.

---

## 5. Database schema

SQLite for v1. Types are written so the DDL also works on Postgres (use `JSONB` there).

```sql
-- Catalog ---------------------------------------------------------------
CREATE TABLE task (
  id            TEXT PRIMARY KEY,           -- 'extract-invoice'
  title         TEXT NOT NULL,
  type          TEXT NOT NULL CHECK (type IN
                ('summarize','extract','qa_kb','tool_call','research')),
  description   TEXT,
  difficulty    TEXT CHECK (difficulty IN ('easy','medium','hard')),
  dataset_name  TEXT,                       -- provenance, e.g. 'HotpotQA'
  dataset_license TEXT,
  metrics_json  TEXT NOT NULL,              -- which metrics apply
  created_at    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE task_case (
  id            INTEGER PRIMARY KEY,
  task_id       TEXT NOT NULL REFERENCES task(id),
  input_json    TEXT NOT NULL,              -- prompt, documents, tool env
  expected_json TEXT,                       -- ground truth / reference
  split         TEXT NOT NULL DEFAULT 'test' CHECK (split IN ('dev','test')),
  content_hash  TEXT NOT NULL UNIQUE        -- detects silent dataset changes
);

CREATE TABLE model (
  id            TEXT PRIMARY KEY,           -- 'ollama/qwen2.5:7b'
  provider      TEXT NOT NULL,              -- ollama|groq|gemini|openrouter|openai
  display_name  TEXT NOT NULL,
  is_local      INTEGER NOT NULL DEFAULT 0,
  price_in_per_mtok  REAL NOT NULL DEFAULT 0,   -- USD per 1M input tokens
  price_out_per_mtok REAL NOT NULL DEFAULT 0,
  context_window INTEGER
);

CREATE TABLE agent (
  id            TEXT PRIMARY KEY,           -- 'react-basic'
  name          TEXT NOT NULL,
  strategy      TEXT NOT NULL CHECK (strategy IN ('direct','react','plan_execute','graph')),
  description   TEXT
);

CREATE TABLE agent_version (
  id            INTEGER PRIMARY KEY,
  agent_id      TEXT NOT NULL REFERENCES agent(id),
  version       TEXT NOT NULL,              -- 'v1', 'v2'
  system_prompt TEXT NOT NULL,
  config_json   TEXT NOT NULL,              -- temperature, max_steps, tools
  prompt_hash   TEXT NOT NULL,
  created_at    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE (agent_id, version)
);

-- Execution -------------------------------------------------------------
CREATE TABLE benchmark (
  id            INTEGER PRIMARY KEY,
  name          TEXT NOT NULL,              -- 'weekly-2026-12-21'
  git_sha       TEXT,                       -- code version, for reproducibility
  seed          INTEGER,
  started_at    TEXT, finished_at TEXT,
  notes         TEXT
);

CREATE TABLE run (
  id            TEXT PRIMARY KEY,           -- uuid
  benchmark_id  INTEGER REFERENCES benchmark(id),
  case_id       INTEGER NOT NULL REFERENCES task_case(id),
  agent_version_id INTEGER NOT NULL REFERENCES agent_version(id),
  model_id      TEXT NOT NULL REFERENCES model(id),
  repetition    INTEGER NOT NULL DEFAULT 0, -- k-th repeat of same config
  status        TEXT NOT NULL CHECK (status IN
                ('success','failed','timeout','error','budget_exceeded')),
  final_output  TEXT,
  started_at    TEXT NOT NULL, ended_at TEXT,
  latency_ms    INTEGER,
  input_tokens  INTEGER NOT NULL DEFAULT 0,
  output_tokens INTEGER NOT NULL DEFAULT 0,
  cost_usd      REAL NOT NULL DEFAULT 0,    -- computed from model prices
  step_count    INTEGER NOT NULL DEFAULT 0,
  is_public     INTEGER NOT NULL DEFAULT 1,
  UNIQUE (benchmark_id, case_id, agent_version_id, model_id, repetition)
);
CREATE INDEX idx_run_agent_model ON run(agent_version_id, model_id);
CREATE INDEX idx_run_case ON run(case_id);

CREATE TABLE span (
  id            TEXT PRIMARY KEY,
  run_id        TEXT NOT NULL REFERENCES run(id) ON DELETE CASCADE,
  parent_id     TEXT REFERENCES span(id),
  seq           INTEGER NOT NULL,           -- order within the run
  kind          TEXT NOT NULL CHECK (kind IN
                ('step','llm_call','tool_call','retrieval','evaluation')),
  name          TEXT NOT NULL,
  input_json    TEXT, output_json TEXT,
  started_at    TEXT NOT NULL, duration_ms INTEGER,
  input_tokens  INTEGER, output_tokens INTEGER, cost_usd REAL,
  status        TEXT NOT NULL DEFAULT 'ok' CHECK (status IN ('ok','error')),
  error         TEXT
);
CREATE INDEX idx_span_run ON span(run_id, seq);

CREATE TABLE tool_call (                    -- denormalized for fast tool analytics
  id            INTEGER PRIMARY KEY,
  span_id       TEXT NOT NULL REFERENCES span(id) ON DELETE CASCADE,
  run_id        TEXT NOT NULL REFERENCES run(id) ON DELETE CASCADE,
  tool_name     TEXT NOT NULL,
  args_json     TEXT, result_json TEXT,
  was_valid_call INTEGER,                   -- schema-valid arguments?
  was_expected   INTEGER,                   -- matches ground-truth call?
  error         TEXT
);

-- Evaluation ------------------------------------------------------------
CREATE TABLE evaluation (
  id            INTEGER PRIMARY KEY,
  run_id        TEXT NOT NULL REFERENCES run(id) ON DELETE CASCADE,
  metric        TEXT NOT NULL,              -- 'exact_match','f1','json_valid',
                                            -- 'faithfulness','task_complete', ...
  score         REAL NOT NULL,              -- normalised 0..1
  passed        INTEGER,
  method        TEXT NOT NULL CHECK (method IN ('deterministic','llm_judge','human')),
  judge_model   TEXT,
  explanation   TEXT,
  UNIQUE (run_id, metric, method)
);

CREATE TABLE failure (
  id            INTEGER PRIMARY KEY,
  run_id        TEXT NOT NULL REFERENCES run(id) ON DELETE CASCADE,
  category      TEXT NOT NULL CHECK (category IN
                ('wrong_answer','hallucination','invalid_json','wrong_tool',
                 'bad_tool_args','tool_error','loop_or_stall','timeout',
                 'refusal','format_violation','context_overflow','other')),
  step_seq      INTEGER,                    -- where it went wrong
  detail        TEXT
);

-- Robustness (S3) -------------------------------------------------------
CREATE TABLE perturbation (
  id            TEXT PRIMARY KEY,           -- 'typo_noise@2'
  kind          TEXT NOT NULL,              -- typo_noise|drop_field|shuffle_docs|...
  severity      INTEGER NOT NULL CHECK (severity BETWEEN 1 AND 3),
  params_json   TEXT
);
-- A perturbed run is a normal run whose input was transformed.
-- As built: run.perturbation_id is NOT NULL and defaults to 'none', a seeded baseline row
-- (severity 0, so the CHECK is BETWEEN 0 AND 3). This keeps the run uniqueness constraint
-- reliable, because SQL treats NULLs as distinct inside UNIQUE constraints.
-- The uniqueness key is (benchmark_id, case_id, agent_version_id, model_id,
-- perturbation_id, repetition). Ad-hoc runs with no benchmark may repeat by design.
ALTER TABLE run ADD COLUMN perturbation_id TEXT NOT NULL DEFAULT 'none' REFERENCES perturbation(id);

-- Consistency (S4) and weekly changelog (S7) ----------------------------
CREATE TABLE consistency (
  benchmark_id  INTEGER NOT NULL REFERENCES benchmark(id),
  case_id       INTEGER NOT NULL REFERENCES task_case(id),
  agent_version_id INTEGER NOT NULL REFERENCES agent_version(id),
  model_id      TEXT NOT NULL REFERENCES model(id),
  k             INTEGER NOT NULL,
  agreement     REAL NOT NULL,              -- share of repeats giving equivalent output
  score_std     REAL NOT NULL,
  PRIMARY KEY (benchmark_id, case_id, agent_version_id, model_id)
);

CREATE TABLE changelog_entry (
  id            INTEGER PRIMARY KEY,
  benchmark_id  INTEGER NOT NULL REFERENCES benchmark(id),
  kind          TEXT NOT NULL CHECK (kind IN ('rank_change','regression','improvement','new_model','new_task')),
  subject       TEXT NOT NULL,              -- agent/model identifier
  delta_json    TEXT NOT NULL,
  created_at    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Public sharing --------------------------------------------------------
CREATE TABLE comparison (
  id            TEXT PRIMARY KEY,           -- short slug for permalink
  case_id       INTEGER NOT NULL REFERENCES task_case(id),
  run_a_id      TEXT NOT NULL REFERENCES run(id),
  run_b_id      TEXT NOT NULL REFERENCES run(id),
  created_at    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Leaderboard (view) ----------------------------------------------------
CREATE VIEW leaderboard AS
SELECT r.model_id, av.agent_id, av.version, t.type AS task_type,
       COUNT(*)                                     AS n_runs,
       AVG(CASE WHEN r.status='success' THEN 1.0 ELSE 0 END) AS completion_rate,
       AVG(e.score)                                 AS mean_quality,
       AVG(r.latency_ms)                            AS mean_latency_ms,
       AVG(r.cost_usd)                              AS mean_cost_usd
FROM run r
JOIN agent_version av ON av.id = r.agent_version_id
JOIN task_case tc     ON tc.id = r.case_id
JOIN task t           ON t.id = tc.task_id
LEFT JOIN evaluation e ON e.run_id = r.id AND e.metric = 'primary'
WHERE r.is_public = 1
GROUP BY r.model_id, av.agent_id, av.version, t.type;
```

**Notes**
- Latency p50/p95 are computed in the exporter (SQLite has no percentile function).
- Each task defines one `primary` metric, so the leaderboard stays comparable.
- Store no personal data. Live playground runs are not persisted unless the user clicks "Share".

---

## 6. Task catalogue and public datasets

All datasets are public and free. **Check each license before redistributing;** store only IDs/hashes, or small samples where the license allows, and link to the source.

| Task type | Example task | Dataset / source | Primary metric |
|---|---|---|---|
| **Summarize** | Summarize news in 3 sentences | CNN/DailyMail, XSum (Hugging Face) | ROUGE-L plus judged faithfulness |
| **Extract** | Receipt/invoice fields to JSON | SROIE (receipts), plus **synthetic** invoices you generate with Faker | JSON-valid + field-level F1 |
| **QA over knowledge base** | Multi-hop question over a doc set | HotpotQA, SQuAD 2.0 (includes unanswerable questions, so it tests hallucination) | Exact match / F1; abstention correctness |
| **Tool call** | Choose the right API and arguments | Berkeley Function-Calling Leaderboard data (BFCL) and your own mock-tool suite | Tool-name accuracy, argument validity, end-state correctness |
| **Research** | "Find 3 facts about topic X with sources" | Live Wikipedia + arXiv APIs, with a **frozen snapshot** for reproducibility | Rubric score; citation validity |
| **Math/reasoning (optional)** | Multi-step word problems | GSM8K | Exact match on final number |

**Free public APIs for tools** (no cost, mostly no key)
- **Wikipedia REST API** and **Wikidata**, for search and facts.
- **arXiv API**, for paper search.
- **Open-Meteo**, for weather (no key).
- **REST Countries**, **World Bank API**, for country and economic data.
- **Frankfurter** or similar open exchange-rate API, for currency conversion.
- **PokeAPI**, a stable, well-documented API that is good for deterministic tool-use tests.

**Reproducibility rule:** live APIs change. For leaderboard runs, route tool calls through a **recorded/mocked layer** (VCR-style cassettes), so the same question gets the same tool result every time. Use live APIs only in the playground.

---

## 7. Evaluation design

1. **Deterministic first** (cheap, trustworthy): exact match, token F1, JSON-schema validity, field-level F1, tool-name and argument match, regex checks, citation URL validity.
2. **LLM judge second**, for open-ended quality (faithfulness, relevance, completeness). Use DeepEval metrics with a **local judge model**; record `judge_model` and show judge-based scores with a different badge from deterministic ones.
3. **Repetitions:** run each (case, agent, model) **k = 3** times; report mean ± std and a **consistency score** (how often the repeats agree).
4. **Statistics:** report 95% bootstrap confidence intervals. Mark a difference as significant only if the intervals do not overlap (or a paired test passes).
5. **Failure classifier:** rules first (invalid JSON, wrong tool name, timeout, loop detection by repeated identical steps), then an optional LLM labeler for ambiguous cases.
6. **Contamination note:** keep a `dev`/`test` split; publish the dev set openly and hold back a rotating slice of the test set.

**Reliability Score (headline metric)** = 0.5 x quality + 0.2 x completion rate + 0.2 x consistency + 0.1 x (1 - normalised failure severity). Publish the formula and let users change the weights in the UI.

---

## 8. API design (optional live backend)

Base: `/api/v1`. JSON only. All endpoints are read-only unless marked **LIVE**.

| Method | Path | Purpose |
|---|---|---|
| GET | `/tasks`, `/tasks/{id}` | Task catalogue and sample cases |
| GET | `/agents`, `/models` | Available configurations |
| GET | `/leaderboard?task_type=&metric=` | Aggregated results |
| GET | `/runs/{id}` | Run with spans, tool calls, evaluations, failures |
| GET | `/comparisons/{slug}` | Public side-by-side report |
| POST | `/live/runs` **LIVE** | Start a run (BYOK or local model) |
| GET | `/live/runs/{id}/stream` **LIVE** | Server-sent events of spans as they happen |
| POST | `/live/compare` **LIVE** | Start two runs on the same case |
| GET | `/health` | Liveness |

Everything under `/live` is **disabled by default** and enabled by an environment flag. The static site never needs it.

**CLI:** `agentscope run --task extract-invoice --agents react@v1,direct@v1 --models ollama/qwen2.5:7b --reps 3`, then `agentscope export --out web/public/data`.

---

## 9. UI / UX specification

**Visual direction:** dark-first, "mission control" aesthetic with a light theme toggle. Data-dense but calm. Reference points are the trace-graph and LLM-dashboard screenshots you shared.

### 9.1 Design system
- **Palette (dark):** background `#0B0F17`, surface `#121826`, border `#1F2A3D`, text `#E6EAF2`, muted `#8A94A8`.
- **Accents:** primary indigo `#6366F1`; success `#34D399`; warning `#FBBF24`; danger `#F87171`; info cyan `#22D3EE`.
- **Agent colors:** assign each agent/model one stable color, used consistently in charts, graph nodes and tables. Color-blind-safe, and never the only signal: add shapes or labels.
- **Type:** Inter (UI), JetBrains Mono (traces, code). Tabular numerals for metrics.
- **Motion:** 150-250 ms easing for hover and panel transitions; animated trace playback; respect `prefers-reduced-motion`.
- **Components:** Tailwind CSS + shadcn/ui; **React Flow** (workflow graph); **Recharts** or visx (charts); Framer Motion (animation); TanStack Table (leaderboard); Monaco or `react-diff-viewer` (output diff).

### 9.2 Pages

1. **Landing:** headline, a looping animation of two agents racing on one task, three live stat tiles (runs benchmarked, models compared, failures categorized), and CTA buttons "Open the Arena" and "View leaderboard".
2. **Arena (hero):** task picker; two agent slots; split view with a **live-animated trace graph** for each side; synchronized timeline; verdict card (winner per metric, with confidence); "Share" button.
3. **Run Inspector:** step timeline; expandable spans (prompt, response, tokens, cost); tool-call table with validity badges; failure banner pointing to the step that failed.
4. **Leaderboard:** sortable table with sparklines, filters (task type, local vs hosted, cost range), weight sliders for the Reliability Score, and a **cost-vs-quality scatter** with the Pareto frontier highlighted.
5. **Dashboard:** KPI strip (Quality, Pass Rate, p95 Latency, Tokens, Cost with deltas), quality-over-time lines, evaluations by category, model radar by dimension, recent alerts and regressions.
6. **Failure Explorer:** failure taxonomy donut, a cluster list ("agents often send bad dates to the weather tool"), and a worst-runs list.
7. **Prompt Lab:** pick an agent; see v1 vs v2 prompt diff and the score change with confidence intervals.
8. **Methodology:** datasets, metrics, formulas, limitations, how to reproduce, changelog.
9. **Contribute:** the YAML task format and a PR checklist.
10. **Break Lab (S3):** pick a task and agents, drag a severity slider per perturbation, and watch a robustness curve (quality vs severity) per agent plus a before/after output diff.
11. **Efficiency Frontier (S2):** full-page Pareto chart with axis toggles (cost, latency, tokens) and filters; part of the Leaderboard but also linkable on its own.
12. **Weekly Changelog (S7):** "what changed this week", with rank-change arrows, regressions flagged and new models or tasks.
13. **Findings (S8):** the narrative write-up with embedded live charts.
14. **Badges and CI (S6):** badge generator (pick agent + metric, get Markdown/HTML snippet) and GitHub Action setup guide.
15. **Failure Dataset (S5):** download links, dataset card, schema and a browsable sample.

**Reliability Score panel (S1):** appears on the Leaderboard and agent pages. Four sliders (quality, completion, consistency, failure severity) that sum to 100%, preset buttons ("Accuracy first", "Cost aware", "Production safe"), animated row reordering, and a "copy link to this ranking" button.

### 9.3 UX requirements
- Responsive; the Arena collapses to tabs on mobile.
- Keyboard accessible; WCAG 2.2 AA contrast; every chart has a data-table alternative.
- Skeleton loaders, empty states with a call to action, and clear error states.
- Every chart shows the sample size `n` and the benchmark date.
- Social card image generated for each shared comparison.

---

## 10. Security and abuse prevention

| Risk | Mitigation |
|---|---|
| Owner's LLM bill runs up | **No owner-paid keys anywhere.** Live mode is local-model or BYOK only |
| BYOK key leakage | Key lives only in browser memory (or `sessionStorage`), sent per request over HTTPS, **never logged or stored**; redact `Authorization` in logs and traces |
| Prompt injection via tool results / web pages | Treat tool output as untrusted data; delimit it in prompts; no tool can write, delete or send anything; the research task uses snapshots |
| Arbitrary code execution | **No code-exec tool** in v1. If added later: isolated container, no network, CPU/time/memory limits |
| SSRF via HTTP tool | Allowlist of domains; block private IP ranges and `localhost`; cap response size; timeouts |
| DoS / spam | Per-IP rate limits (e.g. `slowapi`), max steps, max tokens, run timeouts, concurrency cap, daily global cap, request size limits |
| XSS from model output | Render model output as plain text or sanitized Markdown (DOMPurify); strict CSP; no `dangerouslySetInnerHTML` on raw output |
| Secrets in repo | `.env` is gitignored; `.env.example` only; secret scanning plus `gitleaks` in CI |
| Dependency risk | Dependabot, `pip-audit`, `npm audit`, pinned lockfiles |
| Data privacy | No accounts, no analytics that identify people (use cookieless, privacy-friendly analytics or none); shared reports contain only benchmark data, so warn users **not to paste sensitive content** into live playground tasks |
| Licensing | Dataset license field per task; credit sources; do not redistribute restricted data |
| Misuse of leaderboard | Methodology and model/version/date shown on every score; no claims beyond the tested tasks |

---

## 11. Testing strategy

| Layer | What | Tools |
|---|---|---|
| Unit | Cost calculator, metrics (EM, F1, JSON schema), failure classifier, trace builder | pytest, hypothesis |
| Provider contract | Every provider adapter returns the same shape; token counts present | pytest + recorded responses (VCR) |
| Agent logic | Strategies run end-to-end against a **fake deterministic LLM** (scripted replies) | pytest |
| Integration | Runner to DB to exporter on a 3-case mini benchmark | pytest, temp SQLite |
| API | Endpoint schemas, rate limits, error codes | pytest + httpx, schemathesis |
| Frontend | Components, table sorting, chart data mapping | Vitest, React Testing Library |
| E2E | Landing to Arena to share link (using cached runs) | Playwright |
| Accessibility | Automated + manual keyboard pass | axe, Lighthouse CI |
| Visual regression | Key pages in light/dark | Playwright screenshots |
| Security | SSRF and injection test cases, secret scan | pytest, gitleaks, `bandit` |
| Benchmark sanity | "Canary" agent that always fails and one that always succeeds must score ~0 and ~1 | pytest |

**CI (GitHub Actions, free for public repos):** lint (ruff, eslint) → type-check (mypy, tsc) → tests → build web → Lighthouse → deploy preview. Target at least 80% coverage on `core`, `evaluators` and `store`.

---

## 12. Deployment (all free)

| Piece | Where | Notes |
|---|---|---|
| **Web (static)** | **Cloudflare Pages** (or GitHub Pages / Vercel Hobby) | Unlimited bandwidth on Cloudflare's free tier; auto-deploy from `main` |
| **Data files** | Committed under `web/public/data` (small) or **GitHub Releases** assets / Cloudflare R2 free tier (large) | Use gzip; shard traces by run id and lazy-load |
| **Live API (optional)** | **Hugging Face Space** (Docker, free CPU) or **Oracle Cloud Always Free** ARM VM | Spaces sleep when idle, which is fine for an optional feature |
| **Benchmark compute** | Your machine with Ollama, or a scheduled GitHub Action for small hosted-API runs | No GPU needed if you stick to small models |
| **Database** | SQLite file | Optional Neon/Supabase free tier later |
| **CI/CD** | GitHub Actions | Free minutes for public repos |
| **Domain** | Free `*.pages.dev` subdomain | A custom domain is the only optional cost; skip it |
| **Monitoring** | UptimeRobot free tier plus structured logs | Optional |

**Free-tier caveat:** vendors change limits and terms. Before launch, re-check each service's current free-tier terms. The static-first design means that if any one disappears you can move the site to another static host in minutes.

**Local run:** `docker compose up` (web + api + optional Ollama), or `make dev`.

---

## 13. Repository layout

> **As built (M0):** the Python code is one installable package, `src/agentscope/`, with
> subpackages (`core`, `store`, and later `runner`, `agents`, `providers`, `tools`, `evaluators`,
> `exporter`, `perturb`, `adapters`, `api`). This is simpler than separate `packages/*`
> distributions, and each subpackage keeps the same boundaries. The tree below shows the target
> responsibilities; read `packages/x` as `src/agentscope/x`.

```
agentscope/
├─ README.md   SPEC.md   LICENSE   CONTRIBUTING.md   SECURITY.md
├─ docker-compose.yml   Makefile   .env.example
├─ packages/
│  ├─ core/        # models, trace schema, costs
│  ├─ agents/      # direct, react, plan_execute, graph
│  ├─ providers/   # ollama, groq, gemini, openrouter, openai-compatible
│  ├─ tools/       # sandboxed tools + cassette layer
│  ├─ evaluators/  # deterministic, judge, failure classifier
│  ├─ store/       # SQLAlchemy models, migrations (Alembic)
│  ├─ runner/      # orchestration, resume, budgets
│  ├─ exporter/    # static JSON/Parquet builder, badges, changelog diff
│  ├─ perturb/     # perturbation library for Break mode (S3)
│  ├─ adapters/    # wrappers for triagent, Agentic-RAG, Multimodal-RAG (S9)
│  └─ api/         # FastAPI (optional live mode)
├─ action/         # agentscope-action GitHub Action (S6)
├─ datasets/       # failure-taxonomy dataset card + export scripts (S5)
├─ tasks/          # YAML task definitions + dataset loaders
├─ web/            # Vite + React + Tailwind + shadcn
├─ tests/   .github/workflows/
└─ docs/           # methodology, architecture diagrams, screenshots
```

**Task file example (`tasks/extract-invoice.yaml`):**
```yaml
id: extract-invoice
type: extract
title: Extract invoice fields to JSON
dataset: { name: synthetic-invoices, license: CC0 }
output_schema: { vendor: str, date: date, total: number, currency: str }
primary_metric: field_f1
max_steps: 6
timeout_s: 90
```

---

## 14. Implementation milestones

| # | Milestone | Deliverables | Done when | Est. |
|---|---|---|---|---|
| **M0** | Foundations | Repo, CI, lint/test setup, `core` models, DB schema + migrations, license | `pytest` and CI green | 1-2 days |
| **M1** | Providers + runner | Ollama and one free hosted provider adapter, cost calc, async runner with resume and budgets | A single case runs and stores a trace | 2-3 days |
| **M2** | Agents + tools | `direct`, `react`, `graph` strategies; tool layer with cassette recording; 3 tools | Same case runs through 3 strategies | 2-3 days |
| **M3** | Tasks + evaluators | 5 task types with datasets, deterministic metrics, failure classifier, canary tests | Scores computed; canaries pass | 3-4 days |
| **M4** | First benchmark + exporter | k=3 runs across 2-3 local models; static export; methodology draft | `web/public/data` populated | 2 days |
| **M5** | Web MVP | Landing, Leaderboard, Run Inspector, **Arena (replay mode)**, Methodology | Deployed on Cloudflare Pages | 4-5 days |
| **M6** | Polish + launch | Dark/light themes, a11y pass, Lighthouse >= 90, social cards, README with GIF, launch post | Public repo + live URL | 2-3 days |
| **M7** | Reliability core (S1, S2, S4) | Consistency computation, adjustable Reliability Score panel with shareable URLs, Pareto frontier page | Rankings reorder live; frontier chart shipped | 4-5 days |
| **M8** | Break mode (S3) | `perturb` library, pre-run perturbed benchmark, Break Lab page with robustness curves | Robustness curve for every agent | 5-6 days |
| **M9** | Portfolio agents (S9) | Adapter interface; triagent, Agentic-RAG and Multimodal-RAG benchmarked | Three of your own repos on the leaderboard | 3-4 days |
| **M10** | Failure dataset (S5) | Failure labeling pass, dataset card, Hugging Face upload, Failure Explorer | Dataset public with a DOI-style citation | 2-3 days |
| **M11** | Ecosystem (S6) | Badge generator and static SVG badges, `agentscope-action`, docs, example workflow | Action passes on a sample repo in CI | 4-5 days |
| **M12** | Automation (S7) | Scheduled weekly benchmark workflow, changelog diff engine, Weekly Changelog page | One automated weekly run committed | 3-4 days |
| **M13** | Advanced v2 | Workflow graph, Prompt Lab, replay scrubber, BYOK live mode behind feature flags | Each shipped behind its flag | 1-2 weeks |
| **M14** | Write-up and launch (S8) | Findings page, blog post, demo GIF/video, launch on relevant communities | Post published, links verified | 3-4 days |
| **M15** | Community | Contribution flow, task validation CI, first external PR | First external PR merged | ongoing |

**Sequencing:** ship **M0 to M6** first (about 3 weeks part-time). That is a complete, deployable product. M7 to M14 then add the signature features in the order above (about 5 to 6 more weeks), and each one is independently releasable. Total for everything: roughly **8 to 10 weeks part-time**.

**Order rationale:** M7 and M8 come first because they are the most distinctive and need no new infrastructure. M9 populates the leaderboard with your own work. M10 to M12 build the ecosystem pieces. M14 comes last so the write-up reports real results.

**Free-tier guardrails for S7:** cap the weekly hosted-API slice (for example 20 cases x 2 models), cache responses, back off on rate limits, and fall back to skipping hosted models if a quota is hit, so the workflow never fails the build or costs money.

---

## 15. Success metrics

- **Technical:** reproducible results (re-run variance documented), >= 80% coverage on core packages, Lighthouse >= 90 (performance, accessibility, SEO), $0 monthly cost.
- **Portfolio:** README with GIF and benchmark table, a live URL, a blog post ("What I learned benchmarking N agents on 5 tasks"), and at least one non-obvious finding (e.g. "ReAct with a 7B model fails more often than a direct prompt on extraction").
- **Community:** GitHub stars, forks, and external task contributions.

---

## 16. Risks and open questions

| Risk | Mitigation |
|---|---|
| Local models are weak, so results look uninteresting | Compare across sizes and strategies; the *differences* and failure modes are the story |
| Small hardware makes benchmarks slow | Keep sets small (e.g. 20-30 cases per task), run overnight, resume support |
| LLM-judge bias | Prefer deterministic metrics; label judged scores; report judge model |
| Free API tiers change or rate-limit | Provider abstraction; cache results; do not depend on one vendor |
| Scope creep (now nine extra features) | Ship M0-M6 first as a complete product, then release each signature feature independently, in the order given; never block a release on a later feature |
| Weekly automation breaks on quota or API change | Guardrails in section 14; keep last good data; alert via failed workflow only |
| Perturbation results misread as general claims | Label them "under these perturbations on these tasks"; publish the perturbation code |
| Open question | Hosted-model results: use free tiers (Groq/Gemini/OpenRouter free models), or local only? Decide at M1 |

---

## 17. Signature features: details and acceptance criteria

All nine are committed scope (see section 3.4 and milestones M7 to M14).

| # | Feature | Acceptance criteria |
|---|---|---|
| S1 | Adjustable Reliability Score | Four sliders sum to 100%; table reorders in under 100 ms; weights round-trip through the URL; 3 presets; formula shown in a tooltip |
| S2 | Pareto frontier | Frontier computed correctly (unit-tested against a brute-force check); axes toggle cost/latency/tokens; each point links to its agent page; data-table alternative for accessibility |
| S3 | Break mode | At least 5 perturbation kinds x 3 severities benchmarked; robustness curve per agent; perturbation code unit-tested to be deterministic given a seed; injection perturbation never gives agents extra tool permissions |
| S4 | Consistency | k >= 3 repeats everywhere on the leaderboard; agreement and std shown with the agent card; feeds S1 |
| S5 | Failure dataset | At least 500 labeled failures at launch; documented taxonomy; schema, license (CC-BY-4.0), and a datasheet covering known biases and limitations; no personal data |
| S6 | Badge + Action | Action runs with a single `uses:` line; fails the job when the score drops by more than a configurable threshold; badge SVG regenerates on each export and has a stable URL; no secrets needed for local-model use |
| S7 | Weekly benchmark | Cron workflow succeeds without manual steps; produces a changelog with rank changes and regressions; stays inside free-tier quotas; failure leaves the previous data intact |
| S8 | Write-up | Includes at least 3 non-obvious, quantified findings with charts, the method, limitations and a reproduce-it section |
| S9 | Portfolio agents | Common adapter interface (`run(task_input) -> Trace`); each of the 3 repos benchmarked unchanged except for the adapter; results labeled as "own work" to avoid any appearance of bias; same rules as every other agent |

**Honest-reporting rule:** the leaderboard must show your own agents under the same conditions as all others, with limitations noted. A credible result that includes unflattering numbers is more valuable for a portfolio than a flattering one.
