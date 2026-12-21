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
