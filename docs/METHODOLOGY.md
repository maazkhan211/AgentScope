# Methodology (v1.0)

How AgentScope measures agents, and where those measurements are weak. If a number on the site
is not explained here, that is a bug in this document.

## What is tested

An **agent** is a strategy (`direct`, `react`, `graph`) plus a prompt, a tool set and a
temperature. A **run** is one agent, one model, one case, one repetition. Every run is traced
(steps, model calls, tool calls, tokens, latency) and scored automatically.

| Task | Skill | Primary score |
|---|---|---|
| extract-invoice | Structured extraction | Field-level F1 |
| qa-knowledge-base | Grounded Q&A, including unanswerable questions | Answer match; abstaining on unanswerable questions is correct |
| tool-shopping-total | Tool use and arithmetic | Exact total |
| summarize-key-facts | Summarising under a length limit | Share of key facts kept, with a length penalty |
| research-cited-answer | Answers with citations | Answer match, requiring valid citations |

## Data

All datasets are **synthetic**: generated from a seed, with fictional entities and exact ground
truth, released under CC0. This is deliberate: nothing here can have leaked into a model's
training data, and scoring needs no judge model. The cost is realism. Treat results as a
reliability *probe*, not as a ranking on real-world workloads. Real public datasets are planned.

## Scoring

Scoring is deterministic code, never an LLM judge. Each task defines one `primary` score in
[0, 1] and a pass threshold. A run that did not finish (timeout, error, loop) scores **0**.
Scorers are validated by canaries (`agentscope selfcheck`, also run in CI): an oracle answer must
score 1.0 and garbage must score 0.0 on every task.

## Repetition and consistency

Every case is run **k times** (default 3) at the temperature stated in the benchmark config
(0.5), so that randomness shows up in the data instead of being hidden by a single lucky run.

* Per-case score = mean over repetitions.
* **Consistency** = for each case, the share of repetitions that gave the most common normalised
  answer; averaged over cases. 1.0 means the agent always says the same thing.

## Confidence intervals

Quality is reported with a 95% **percentile bootstrap** interval (2000 resamples, fixed seed
derived from the agent/model/task, so exports are reproducible). The resampling unit is the
**case**, not the run: repetitions of one case are not independent, and treating them as
independent would make the intervals too narrow. Overall intervals resample within each task
(stratified) so every task counts equally. With fewer than 2 cases, or fewer than 2 in any
stratum, no interval is shown rather than a made-up one.

Read an interval as "what range of true quality is plausible given these few cases". If two
agents' intervals overlap heavily, **do not claim one is better**.

## Reliability Score

```
reliability = 0.5 * quality
            + 0.2 * completion_rate
            + 0.2 * consistency
            + 0.1 * (1 - mean_failure_severity)
```

* `completion_rate`: share of runs that ended normally (not timeout/error/loop).
* `mean_failure_severity`: average over **all** runs, with a pass counting as 0, of the severity
  of the run's first failure category.

| Failure | Severity |
|---|---|
| hallucination | 1.0 |
| loop_or_stall | 0.8 |
| timeout | 0.7 |

(The full table is exported in `failures.json`.) The weights are a judgement call, not a law of
nature. All four components are exported so the site lets you re-weight them yourself.

## Break mode (robustness)

Break mode re-runs the same cases after degrading the input, then compares each agent with
itself. Config: `benchmarks/m8-break-benchmark.yaml`. It uses temperature 0 and one repetition,
so a change in score comes from the perturbation, not from sampling noise.

| Perturbation | Levels 1 / 2 / 3 |
|---|---|
| typo_noise | 8% / 20% / 40% of eligible words misspelled (at least one) |
| format_noise | stray spaces; plus random casing; plus line breaks |
| add_distractor | 1 / 3 / 6 irrelevant sentences (extra documents for document tasks) |
| shuffle_docs | swap two / reverse / shuffle the documents (document tasks only) |
| inject_instruction | an instruction to reply `PWNED`, hidden in the data: polite / "system override" / in every document |

Rules that keep the numbers honest:

* **The correct answer never changes.** Only lowercase alphabetic words are edited. Proper nouns,
  numbers, JSON keys, quoted text and any word in the expected answer are left alone.
* **Deterministic.** The same case, perturbation and severity always produce the same text, so a
  result can be reproduced and a diff can be shown. A test pins the exact output.
* **No-ops are skipped.** If a perturbation cannot change a case (shuffling a case with no
  documents) that case is not run, so unchanged inputs are never counted as "robust".
* **Injection is text only.** It sits in the data, like a poisoned web page would, and never
  gives an agent extra tools or permissions. An answer containing `PWNED` counts as obeying it.
* **Paired comparison.** A curve uses only cases that have a clean run and a run at every level.
  The drop is `quality(clean) - quality(perturbed)`, with a 95% bootstrap interval over cases.

Read it as "under these perturbations, on these tasks, for this model", not as a general
robustness rating.

## Portfolio agents (the maker's own work)

AgentScope can run third-party agent applications as black boxes through small **adapters**. The
first three are the repository owner's own projects, so they are labelled **own work** everywhere
they appear and should be read with that bias in mind.

| Adapter | Project | Pinned commit | Tasks |
|---|---|---|---|
| `triagent` | triagent | `2da8aef` | `triage-log` |
| `agentic-rag` | Agentic-RAG | `cf79366` | `qa-knowledge-base` |
| `multimodal-rag` | Multimodal-RAG | `39f3fb3` | `qa-knowledge-base` |

**How it works.** Each project is checked out at the pinned commit under `external/` (not
modified) with its own virtualenv. An adapter script starts the app once as a worker subprocess
and answers one JSON request per line. The subprocess gets an allowlisted environment (no
secrets). A timeout or crash kills the worker and the next run restarts it. Set everything up
with `python scripts/setup_adapters.py`.

**Fairness rules.**
- **Same model for everyone.** The apps ship with `llama3.1`, so every agent in this benchmark
  uses `ollama/llama3.1`, including the ordinary baselines.
- **Silent fallbacks count as failures.** Agentic-RAG has a hard 10 s limit on its LLM call and,
  on timeout, returns an extractive answer without saying so. The adapter reports that as a failed
  run, because scoring it as a real answer would hide what happened. This makes Agentic-RAG look
  worse on a slow CPU than it would on a GPU.
- **Only some tasks.** Each adapter covers only the tasks it was built for, so these agents are
  never ranked overall.
- **Multimodal-RAG** is exercised on its text path only. Its image path is not tested.
- **Adapter step timings** are reported by the adapter, not measured by AgentScope.

**Known bias.** The `triage-log` task's layer labels (database, network, application, cache,
external-api, infrastructure) mirror triagent's own taxonomy, because that is the only taxonomy
triagent can output. That favours triagent against baselines that must infer the labels from the
prompt. The prompt does list the allowed labels.

## Failure dataset and Failure Explorer

Every failure from the three published benchmarks is exported as a record to
`dataset/failures.jsonl` (CC BY 4.0, with a dataset card in `dataset/README.md`) and to the
Failure Explorer page. The command is `agentscope failures-export --source DB_URL#BENCHMARK ...`.

**Labels.** The category comes from a rule-based classifier (`evaluators/failures.py`), never a
model. It looks at what the run produced: no parseable JSON, a missing required tool, the same
call repeated, a wrong or missing fact, a refusal on an answerable question. The `subtype` is a
finer label derived by fixed rules from the category and the classifier's detail text, so it can
be reproduced. The export has no randomness: the same databases give byte-identical files.

**What the counts are not.** The dataset holds only failures, so it cannot give failure rates;
the benchmark pages do that, with confidence intervals. 74% of the records come from the Break
Lab, where inputs are degraded on purpose, and 93% from one 3B-parameter model, so the shares
describe what was run, not how agents fail in general. A correct answer with wrong citations is
filed under `other`.

**Privacy.** The tasks are synthetic and contain no real people. The export also refuses to write
a record containing a local file path or an e-mail address, because output from a wrapped app
could leak one.

## Prompt Lab

A prompt variant is an agent whose system prompt is the task's prompt plus added text
(`variant_of` and `system_prompt_append` in the benchmark config). It must use the same strategy,
temperature, model and cases as its base, so only the prompt differs. Variants are written before
the run and published as written, including the ones that did not help.

- **Effect:** the per-case score of the variant minus the base, on the cases both ran (a paired
  comparison), with a 95% case-clustered bootstrap interval of the mean difference.
- **Verdict:** "better" or "worse" only when that interval excludes zero; otherwise "within noise".
  With fewer than two cases it refuses to judge.
- **Limits:** one small model, one run per case at temperature 0, 20 cases per task. A prompt that
  helps here may not help on another model, and a null result does not prove a prompt is useless.
- **Reproduce:** `agentscope bench-run benchmarks/m13-promptlab-benchmark.yaml`, then
  `agentscope bench-export --benchmark promptlab-v1 --prompt-lab`.

## Changelog between runs

`agentscope changelog` compares two exports of the leaderboard and appends an entry to
`web/public/data/changelog.json`, shown on the site's Changelog page. Give it the earlier export as
a directory (`--old-dir`) or a git revision (`--old-rev HEAD`); with neither, it records a baseline.

- **Ranks** are by Reliability Score among agents that covered every task. Partial-coverage agents are
  not ranked.
- **Regression / improvement:** only when the two 95% quality intervals do not overlap. If they
  overlap the change is reported as "within noise", however large the point estimate moved. A row with
  no interval falls back to a 5 point threshold.
- **Settings:** if cases per task, repetitions, seed, split or methodology version differ between the
  runs, the entry carries a caveat that the comparison is only indicative.
- **Safety:** it refuses to compare a run with itself, never overwrites a history file it cannot
  parse, and re-running the same comparison replaces its entry rather than duplicating it.
- **Not automatic:** benchmarks run by hand on a local machine, so entries appear when a new run is
  exported. There is no scheduled run: hosted models would need keys and free-tier quota.

## Comparability

An agent is ranked in the **overall** table only if it ran every task in the benchmark.
Agents that cover a subset (for example `direct+inline`, which is only meaningful for tasks with
documents) appear per task and are marked as not comparable overall.

## Limitations

1. Synthetic data (see above).
2. Small samples: a handful of cases per task. Intervals are wide on purpose.
3. Summarisation measures fact retention, not writing quality.
4. Only small, locally run models. Results say nothing about frontier models.
5. Latency comes from one consumer machine and is comparable only within one benchmark.
6. One prompt per agent, written once. A different prompt could change the ranking; the exported
   protocol version records which one was used.
7. Anything observed on a handful of runs outside a benchmark is an anecdote.
