# Launch post (draft, last read 2026-12-24)

Before posting: the repository is private, so the code link and the release download only work
once it is public. The numbers below were re-checked on 2026-12-24 against `leaderboard.json`
(first benchmark) and `break.json` (Break Lab) in `web/public/data`. If you re-run a benchmark,
re-check them again.

---

## I tested four AI agent designs 204 times. More machinery didn't help.

Most agent demos show one lucky run. I wanted to know how often an agent *actually* works, so I
built **AgentScope**: a free, open-source lab that runs the same tasks through different agent
designs, repeats every run, and publishes the results with confidence intervals and full
step-by-step traces.

**Live site:** <https://agentscope.maazrehman368.workers.dev> · **Code:** <https://github.com/maazkhan211/AgentScope>

### What I measured

Four agent designs on one small local model (`qwen2.5:3b`, running on a CPU, $0):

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

1. **On a 3B model, adding agent machinery didn't help.** `react` scored far below plain
   prompting (18% vs 53%, and the intervals don't overlap). The graph planner was lower too (42%),
   but its interval overlaps plain prompting's, so I can't call that a real gap. Invalid JSON was
   the single biggest cause of failure for both (about half of `react`'s failures and 4 in 10 of
   the planner's): the model often couldn't follow the tool-call format. My reading is that
   complexity has a cost when the model can't reliably follow a protocol.
2. **Consistency and quality are different things.** `react` was among the most repeatable agents
   (77% agreement across repeats, the planner 75%) and the least accurate: it was reliably wrong.
3. **On the two document tasks, pasting the documents into the prompt beat giving the model a
   tool to look them up**: Q&A 100% vs 8% for react, research 70% vs 0%, with no interval overlap
   in either. (Plain `direct` scores 0% there by design: it has no access to the documents.)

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

### Since that first run

- **Break mode.** I made the inputs messier (typos, odd formatting, distractor sentences,
  shuffled documents, and a hidden "reply PWNED" instruction) without changing the right answer.
  Typos and formatting moved scores much less than the injection did: plain prompting went from
  55% to 0-5% quality, and the model followed the planted instruction in 45-60% of runs. That is
  20 cases per level and one repetition, so the intervals are wide.
- **A failure dataset.** 627 labelled failures with the input, expected answer and output, under
  CC BY 4.0, plus a page to browse them.
- **A CI check.** A GitHub Action that runs your own agent on fixed cases and fails the build if
  quality drops below a baseline you commit.
- **My own projects as agents.** Three of my repos run as black boxes next to plain baselines,
  labelled as my own work. On incident triage, plain prompting scored 79% and my triage agent
  71%, but the intervals overlap, so I'm not claiming a difference.

### What's next

More models (every result here is one 3B model) and a changelog of what moved between runs. If
you have an agent you'd like tested, open an issue.

---

## Short version (for X / LinkedIn)

I ran 4 AI agent designs through 204 repeated tasks on a free local 3B model and published every trace. ReAct scored 18% vs 53% for plain prompting; invalid JSON was its top failure. Small samples, synthetic data. Free, open source: https://agentscope.maazrehman368.workers.dev #AI #LLM

(265 characters with the link counted as 23; X allows 280.)
