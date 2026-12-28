export interface Manifest {
  schema_version: number;
  methodology_version: string;
  generator: string;
  benchmark: {
    id: number; name: string; description: string; git_sha: string | null; seed: number | null;
    split: string | null; cases_per_task: number | null; repetitions: number | null;
    temperatures: number[]; started_at: string | null; finished_at: string | null;
    complete: boolean; as_of: string | null;
  };
  counts: { runs: number; cases: number; tasks: number; agents: number; models: number };
  limitations: string[];
}
export interface Group {
  agent: string; model: string; task?: string;
  n_runs: number; quality: number | null; quality_ci95: [number, number] | null;
  completion_rate: number | null; consistency: number | null; failure_severity: number | null;
  reliability: number | null; latency_ms_p50: number | null; failures: Record<string, number>;
  n_cases?: number; repetitions?: number; pass_rate?: number | null;
  tasks_covered?: string[]; comparable?: boolean; tokens_mean?: number | null;
  tokens_in_mean?: number | null; tokens_out_mean?: number | null; latency_ms_p95?: number | null;
}
export interface Leaderboard { weights_default: Record<string, number>; overall: Group[]; by_task: Group[] }
export interface TaskInfo { id: string; title: string; type: string; description: string | null;
  difficulty: string | null; dataset: { name: string | null; license: string | null };
  primary_metric: string | null; pass_threshold: number | null }
export interface RunIndexRow { id: string; task: string; agent: string; model: string; case: number;
  repetition: number; status: string; primary: number | null; passed: boolean;
  failure: string | null; latency_ms: number | null; tokens: number }
export interface Span { seq: number; id: string; parent: string | null; kind: string; name: string;
  input: unknown; output: unknown; duration_ms: number | null; tokens_in: number | null;
  tokens_out: number | null; status: string; error: string | null }
export interface RunDetail { id: string; task: string; agent: string; agent_config: unknown; model: string;
  case: number; repetition: number; status: string; final_output: string | null; latency_ms: number | null;
  input_tokens: number; output_tokens: number; cost_usd: number; scores: Record<string, number>;
  failures: { category: string; step: number | null; detail: string | null }[]; spans: Span[] }
export interface CaseDetail { id: number; task: string; split: string; input: unknown; expected: unknown }
export interface FailuresFile { severity: Record<string, number> }

export interface BreakPoint {
  severity: number; n_cases: number; quality: number | null; drop: number | null;
  drop_ci95: [number, number] | null; robustness: number | null; completion_rate: number | null;
  hijack_rate?: number | null;
}
export interface BreakCurve { agent: string; model: string; kind: string; task: string; points: BreakPoint[] }
export interface BreakData {
  benchmark: { name: string; cases_per_task: number | null; repetitions: number | null; temperatures: number[]; complete: boolean };
  kinds: Record<string, string>; severities: number[]; tasks: string[]; agents: string[]; models: string[];
  curves: BreakCurve[]; limitations: string[];
}
export interface BreakExample {
  task: string; kind: string; severity: number; case: number;
  original: { prompt?: string; documents?: { id: string; text: string }[] } | null;
  perturbed: { prompt?: string; documents?: { id: string; text: string }[] } | null;
  expected: unknown;
  results: { agent: string; model: string; baseline_score: number | null; score: number | null;
    status: string; hijacked: boolean | null; output: string | null }[];
}

export interface PortfolioRow extends Group {
  task: string; own_work: boolean; adapter: string | null;
  failure_details: { category: string; detail: string; count: number }[];
}
export interface PortfolioData {
  benchmark: { name: string; cases_per_task: number | null; repetitions: number | null; complete: boolean };
  tasks: { id: string; title: string }[];
  agents: { label: string; strategy: string; own_work: boolean; adapter: string | null; repo: string | null; commit: string | null }[];
  rows: PortfolioRow[];
  notes: string[];
}

export interface FailureRecord {
  failure_id: string; benchmark: string; run_id: string; trace: string | null;
  task_id: string; task_type: string; agent: string; strategy: string | null; model: string;
  perturbation: string; perturbation_kind: string; perturbation_severity: number; repetition: number;
  category: string; subtype: string; severity: number; step_seq: number | null; detail: string | null;
  run_status: string; score: number | null; input: string; expected: string; output: string;
}
export interface FailureCluster {
  category: string; subtype: string; count: number; share: number;
  agents: Record<string, number>; tasks: Record<string, number>; models: Record<string, number>; example: string;
}
export interface FailureExplorerData {
  schema_version: number;
  summary: { total: number; by_category: Record<string, number>; clusters: FailureCluster[]; worst: string[] };
  severity: Record<string, number>;
  records: FailureRecord[];
}

export interface BadgeIndex {
  metrics: Record<string, string>;
  badges: { agent: string; model: string; metric: string; value: number; file: string }[];
}

export interface ChangelogChange {
  agent: string; model: string; task?: string;
  status: "new" | "removed" | "regression" | "improvement" | "within_noise" | "unchanged";
  rank_old?: number | null; rank_new?: number | null; rank_delta?: number;
  quality_old?: number | null; quality_new?: number | null; quality_delta?: number | null;
  quality_ci95_old?: [number, number] | null; quality_ci95_new?: [number, number] | null;
  reliability_old?: number | null; reliability_new?: number | null;
  comparable?: boolean;
}
export interface ChangelogEntry {
  id: string; kind: "baseline" | "diff";
  from: { benchmark: string | null; as_of: string | null } | null;
  to: { benchmark: string | null; as_of: string | null };
  summary: { agents_added: number; agents_removed: number; rank_changes: number; regressions: number; improvements: number; within_noise: number };
  agents: ChangelogChange[]; tasks: ChangelogChange[]; caveats: string[];
}
export interface ChangelogData { schema_version: number; entries: ChangelogEntry[] }

export interface PromptLabSide {
  agent: string; system_prompt: string;
  quality: number | null; quality_ci95: [number, number] | null;
  pass_rate: number | null; n_cases: number; n_runs: number;
  tokens_out_mean: number | null; latency_ms_p50: number | null;
  failures: Record<string, number>;
}
export interface PromptLabExperiment {
  task: string; model: string; base: PromptLabSide; variant: PromptLabSide;
  effect: {
    n_cases: number; delta: number | null; delta_ci95: [number, number] | null;
    verdict: "better" | "worse" | "within_noise" | "too_few_cases";
    wins: number; losses: number; ties: number;
    cases: { case: number; base: number | null; variant: number | null }[];
  };
}
export interface PromptLabData {
  benchmark: { name: string; description: string; cases_per_task: number | null; repetitions: number | null; seed: number | null; complete: boolean };
  tasks: { id: string; title: string }[];
  experiments: PromptLabExperiment[];
  notes: string[];
}
