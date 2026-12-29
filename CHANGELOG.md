# Changelog

All notable changes to AgentScope. Versions follow [Semantic Versioning](https://semver.org/);
while the major version is 0, minor releases may change things that are not yet documented as
stable. Benchmark results are versioned separately (the methodology version is in every export).

## [Unreleased]

### Changed
- The site moved to https://agentscope-lab.netlify.app. The previous Cloudflare Workers address failed to load in a real browser on at least one network, so the README, citation, package metadata and social tags now point to the new address.
- The top navigation stays on one line: six main pages, the rest under "More", and a single "Menu"
  button on narrow screens (closes on Escape, on a click outside and on navigation).

### Changed (docs)
- Dataset card: the licensing section now states which models produced the outputs (Qwen2.5-3B 93%,
  Llama 3.1 7%), the relevant clause of each licence, the required notices, and how to filter by
  model.

### Fixed
- "Skip to content" no longer sends keyboard users to a "Page not found" page; it moves focus to the
  main content.

## [0.2.0] - 2026-12-28

The website gains the pieces that make results easier to trust and explore. No change to how
benchmarks are scored, so results from 0.1.0 remain comparable (methodology version 1.0).

### Added
- Findings page: five findings with charts, each with a "what this does not show" line, plus method,
  limitations and reproduce steps. Numbers and headline wording are computed from the exported data,
  and a gap is called a gap only when the 95% intervals do not overlap.
- Replay scrubber on the run page: play, pause or drag back through a run's model and tool calls;
  the trace and the workflow graph show only what had happened by that step. The Arena shares the
  same replay logic.
- Workflow graph on the run page: steps left to right with handoff arrows, tool calls hanging under
  the step that made them, per-node time, tokens and status on hover or focus.
- Prompt Lab: prompt-variant agents (`variant_of`, `system_prompt_append`), a paired-effect export
  (`bench-export --prompt-lab`) and a Prompt Lab page that diffs the prompts and reports the score
  change with an interval.
- `agentscope changelog`: diff two leaderboard exports (rank changes, regressions flagged only when
  intervals do not overlap, new and removed agents) and a Changelog page on the site.

### Changed
- Docs and the Badges page now pin the Action at `@v0.2.0`.
- The README has a new demo GIF and an accurate status line.

### Not included
- A live "bring your own key" playground (it needs a server, which would end the free, static
  design) and a scheduled weekly benchmark run (hosted models would need keys and quota).

## [0.1.0] - 2026-12-24

First public version.

### Harness
- Agent strategies: `direct`, `react` and `graph` (LangGraph, optional), with a tool layer, limits
  (steps, time, cost) and full run tracing.
- Providers: local Ollama, plus bring-your-own-key hosted providers. Benchmarks are free-only by
  construction.
- SQLite storage with Alembic migrations.

### Tasks and scoring
- Six synthetic task types: extraction, Q&A over documents, tool use, summarisation, cited
  research and incident-log triage. Deterministic scorers and a rule-based failure classifier, with
  canary checks that the scorers score an oracle 1 and garbage 0. No model judges any score.

### Benchmarks
- Resumable benchmark runner with consistency across repetitions, case-clustered bootstrap
  confidence intervals and an adjustable Reliability Score.
- Break mode: five input perturbations at three severities, including prompt injection.
- Portfolio agents: run third-party agent apps as black boxes through small adapters, labelled as
  the maker's own work.

### Website
- Static React site (Cloudflare): leaderboard with shareable weight sliders, cost-vs-quality
  frontier, side-by-side Arena replay, run inspector, Break Lab, Portfolio, Failure Explorer,
  Badges and methodology. Light and dark themes.

### Ecosystem
- `dataset/failures.jsonl`: 627 labelled failures (CC BY 4.0) with a dataset card.
- Static SVG badges generated on export.
- `agentscope ci-run` and the `action/` GitHub Action: test your own agent on fixed cases and fail
  the build when quality drops below a committed baseline (see `docs/CI.md`).

### Known limits
- Small local models, synthetic tasks and small samples. Read the intervals, and the Limitations
  section of `docs/METHODOLOGY.md`, before quoting a number.
- The Action (`maazkhan211/AgentScope/action@v0.1.0`) can be used by others only once the repository is public.
