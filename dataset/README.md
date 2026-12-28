---
license: cc-by-4.0
language:
  - en
pretty_name: AgentScope failure dataset
size_categories:
  - n<1K
tags:
  - ai-agents
  - evaluation
  - failure-analysis
  - benchmark
  - synthetic
configs:
  - config_name: default
    data_files: failures.jsonl
---

# AgentScope failure dataset

627 labelled failures of AI agents, collected from the benchmarks published at
<https://agentscope.maazrehman368.workers.dev> and produced by the open-source
[AgentScope](https://github.com/maazkhan211/AgentScope) harness. Each record says what the agent
was asked, what it answered, what was expected, and how and why the answer counts as a failure.

It is a small, honest dataset: small local models, synthetic tasks, one harness. Read the
"Biases and limits" section before drawing conclusions from the counts.

## Files

| File | Contents |
|---|---|
| `failures.jsonl` | one JSON object per line, 627 lines, sorted and byte-reproducible from the benchmark databases |

Re-create it with `agentscope failures-export` (see the repository README). The same records feed
the Failure Explorer page of the website.

## Fields

| Field | Type | Meaning |
|---|---|---|
| `failure_id` | string | stable id (first 16 hex characters of a SHA-256 over benchmark, run and label) |
| `benchmark` | string | `first-local-benchmark`, `break-lab-v1` or `portfolio-v1` |
| `run_id` | string | id of the run; for `trace` not null, `<trace>/<run_id>.json` exists on the website |
| `trace` | string or null | `runs`, `portfolio/runs`, or null (Break Lab runs have no per-run page) |
| `task_id`, `task_type` | string | which task, and its kind (`summarize`, `extract`, `qa_kb`, `tool_call`, `research`, `triage`) |
| `agent`, `strategy` | string | agent label and how it works (`direct`, `react`, `graph`, `external`) |
| `model` | string | e.g. `ollama/qwen2.5:3b` |
| `perturbation`, `perturbation_kind`, `perturbation_severity` | string, string, int | the input change applied (`none` for clean inputs), see Break mode |
| `repetition` | int | repetition index of the same case |
| `category` | string | one of the 12 categories below |
| `subtype` | string | finer label derived from the classifier's detail text (below) |
| `severity` | float 0..1 | how serious the category is judged to be (used by the Reliability Score) |
| `step_seq` | int or null | the step the failure is attributed to, when known |
| `detail` | string | the classifier's explanation |
| `run_status` | string | `failed` (the run itself failed) or `success` (it ran, but the answer was wrong) |
| `score` | float | the run's primary task score, 0..1 |
| `input`, `expected`, `output` | string / object | task input as the agent saw it (after any perturbation), the reference answer, and the agent's final output. Long text is truncated and marked |

### Categories

`wrong_answer`, `hallucination`, `invalid_json`, `wrong_tool`, `bad_tool_args`, `tool_error`,
`loop_or_stall`, `timeout`, `refusal`, `format_violation`, `context_overflow`, `other`.
Not every category occurs in this release. `hallucination`, `tool_error`, `timeout` and
`context_overflow` have no records yet.

### Subtypes

Derived by fixed rules from the category and the classifier's own detail text, so they are
reproducible and not a second opinion. Examples: `missing_facts`, `wrong_value`,
`declined_answerable_question`, `no_valid_action`, `no_json_in_reply`, `repeated_call`,
`repeated_no_action`, `wrong_or_missing_citations`, `silent_fallback`, `wrong_severity`,
`wrong_layer`, and `obeyed_injected_instruction` (a prompt-injection perturbation was followed).
Records that match no rule get `unspecified`; in this release there are none.

## How the labels were made

There is no human annotation and no judge model. A deterministic classifier assigns the category
from the run: whether the output parsed, whether required tools were used, whether the same call
repeated, and how the scorer compared the answer with the expected one. It is documented in
`docs/METHODOLOGY.md`. This makes labels reproducible and cheap, and it also means they inherit
the classifier's blind spots. For example, a correct answer with wrong citations is filed under
`other`.

## Composition

| | |
|---|---|
| Records | 627 |
| Benchmarks | Break Lab 461, first local benchmark 122, portfolio 44 |
| Models | `qwen2.5:3b` 583, `llama3.1` 44 |
| Agents | react 280, direct 219, direct+inline 76, graph 36, triagent 14, agentic-rag 2 |
| Tasks | research 233, qa 172, extract 76, tool use 73, summarize 49, triage 24 |
| Inputs | 193 clean, 434 perturbed |

## Biases and limits

- **Skewed toward one small model.** 93% of records come from a 3B-parameter model run on a CPU.
  Larger or hosted models fail differently. Do not generalise from the category shares.
- **Skewed toward what was run.** 74% of records come from the Break Lab, where inputs were
  degraded on purpose. Filter on `perturbation_kind == "none"` for clean-input failures.
- **Synthetic tasks.** Inputs are generated, with fictional companies, people and documents, and
  have regular structure. Real workloads are messier.
- **Unequal agents.** The react agent produced the most records (280). The largest share of them
  (45%) is invalid JSON, a small model failing to follow the tool-call format, which says more
  about the model than about the strategy.
- **Not a count of how often agents fail.** It contains only failures, so it cannot give rates.
  The benchmark pages report rates with confidence intervals.
- **Rule-based labels.** See above. Some categories are unused, and the subtype rules cover only
  the failure patterns seen so far.
- **Small.** 627 records: enough to browse and to prototype a classifier, not to train a model.

## Personal data

The tasks are synthetic. The inputs and expected answers contain no real people or companies.
Model outputs were produced by local models in response to those inputs. The export refuses to
write any record that contains a local file path or an e-mail address, and none was found. If you
find something that looks personal, please open an issue.

## Licensing

The labels, the task data (generated, CC0-1.0) and this card are released under **CC BY 4.0**.

The `output` field is different: it is text produced by two language models, each under its own
licence, and the CC BY grant covers only what this dataset's author can license.

| Model | Records | Licence | What to know |
|---|---|---|---|
| `qwen2.5:3b` | 583 (93%) | [Qwen Research License](https://huggingface.co/Qwen/Qwen2.5-3B/blob/main/LICENSE) | The licence grants the model for **non-commercial** use, meaning research or evaluation only; commercial use needs a licence from Alibaba Cloud. Section 4(b) asks that if you use the model or its outputs to create, train, fine-tune or improve an AI model that you distribute, you display "Built with Qwen" or "Improved using Qwen" in its documentation. |
| `llama3.1` | 44 (7%) | [Llama 3.1 Community License](https://github.com/meta-llama/llama-models/blob/main/models/llama3_1/LICENSE) | Section 1(b)(i) asks that if you use the model or its outputs to create, train, fine-tune or improve an AI model that you distribute, the new model's name begins with "Llama". |

How we read this (not legal advice): the licences define the covered "materials" as the model
weights, code and documentation, not the text a model generates, and this dataset does not contain
any model weights. Both licences do mention outputs in the clauses above, and we have not tested
whether those clauses reach people who never accepted the licences themselves. If you plan to train
a model on these records, follow the clauses to be safe. If you plan any commercial use of the
Qwen-derived records, check with Alibaba Cloud first. Every record has a `model` field, so you can
filter either family out, for example `model != "ollama/qwen2.5:3b"`.

Notices:

- Built with Llama. Llama 3.1 is licensed under the Llama 3.1 Community License, Copyright ©
  Meta Platforms, Inc. All Rights Reserved.
- Qwen is licensed under the Qwen RESEARCH LICENSE AGREEMENT, Copyright (c) Alibaba Cloud. All
  Rights Reserved.

AgentScope only evaluated these models. It did not copy, modify or redistribute them.

## Citation

```bibtex
@dataset{agentscope_failures_2026,
  title  = {AgentScope failure dataset},
  author = {Rehman, Maaz},
  year   = {2026},
  url    = {https://github.com/maazkhan211/AgentScope/tree/main/dataset},
  note   = {627 labelled agent failures, version 1}
}
```

A DOI is not assigned yet. Archiving a tagged release on Zenodo would give one.
