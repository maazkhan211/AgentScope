# Launch post (draft)

Fill in the three `<…>` placeholders after deploying. Numbers below come from the first
benchmark in `web/public/data`; re-check them against the live site before posting.

---

## I tested four AI agent designs 204 times. The "smarter" ones lost.

Most agent demos show one lucky run. I wanted to know how often an agent *actually* works, so I
built **AgentScope**: a free, open-source lab that runs the same tasks through different agent
designs, repeats every run, and publishes the results with confidence intervals and full
step-by-step traces.

**Live site:** <https://agentscope.maazrehman368.workers.dev> · **Code:** <https://github.com/maazkhan211/AgentScope>

### What I measured

Four agent designs on one small local model (`qwen2.5:3b`, running on a laptop, $0):

- **direct**: ask the model once
- **direct+inline**: same, but with the documents pasted into the prompt
- **react**: a tool-using loop (calculator, knowledge-base lookup)
- **graph**: a LangGraph plan, execute, replan, synthesise workflow

Five synthetic tasks (invoice extraction, grounded Q&A, shopping totals with tools, summarising,
cited research answers), 4 cases each, 3 repetitions at temperature 0.5. Scoring is plain code,
not an LLM judge.

### What happened

| Agent | Quality (95% CI) | Consistency |
|---|---|---|
| direct | 53% (45–60) | 60% |
| graph | 42% (32–52) | 75% |
| react | 18% (10–27) | 77% |
| direct+inline | 85% (69–96) | 67% |

(`direct+inline` only ran the two tasks that have documents, so it isn't ranked against the rest.)

1. **On a 3B model, adding agent machinery made things worse.** The tool-using designs mostly
   failed by emitting invalid JSON, not by reasoning badly. Complexity has a cost when the model
   can't reliably follow a protocol.
2. **Consistency and quality are different things.** `react` was the most repeatable agent and the
   least accurate: it was reliably wrong.
3. **On the two document tasks, pasting the documents into the prompt beat giving the model a
   tool to look them up**: Q&A 100% vs 8% for react, research 70% vs 0%. (Plain `direct` scores
   0% there by design: it has no access to the documents.)

### How to read this honestly

- The data is **synthetic**: fictional entities, exact answers. Good for isolating skills, not a
  stand-in for real workloads.
- **4 cases per task is small.** That's why the site shows intervals; where they overlap, I'm
  not claiming a winner.
- One small model, one prompt per agent. A better prompt could move these numbers, and a bigger
  model probably would too.
- Everything, including the scoring canaries and the methodology, is in the repo.

### Why it's free

Benchmarks run locally and are saved as static JSON. The site is static, so hosting is free.
Nobody, including me, pays for anyone's API calls.

### What's next

An adjustable Reliability Score, a cost-vs-quality frontier, a "break mode" that perturbs inputs
to test robustness, and more models. If you have an agent you'd like tested, open an issue.

---

## Short version (for X / LinkedIn)

I ran 4 AI agent designs through 204 repeated tasks on a free local model and published every
trace. The finding: on a 3B model, tool-using agents scored 18% vs 53% for plain prompting,
mostly from invalid JSON. Small samples, synthetic data, intervals shown. Free & open source:
https://agentscope.maazrehman368.workers.dev #AI #LLM #agents
