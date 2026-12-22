import type { Group } from "../types";

export const KEYS = ["quality", "completion", "consistency", "severity"] as const;
export type Key = (typeof KEYS)[number];
export type Weights = Record<Key, number>;

/** Must match DEFAULT_WEIGHTS in src/agentscope/benchmark/reliability.py. */
export const DEFAULT_WEIGHTS: Weights = { quality: 50, completion: 20, consistency: 20, severity: 10 };

export const LABELS: Record<Key, string> = {
  quality: "Quality",
  completion: "Completion",
  consistency: "Consistency",
  severity: "Low failure severity",
};

/** Weighted mean of the four components (weights are normalised, so any scale works). */
export function reliability(
  r: Pick<Group, "quality" | "completion_rate" | "consistency" | "failure_severity">,
  w: Weights,
): number | null {
  if (r.quality == null || r.completion_rate == null || r.consistency == null || r.failure_severity == null)
    return null;
  const total = KEYS.reduce((a, k) => a + w[k], 0);
  if (total <= 0) return null;
  return (
    (w.quality * r.quality +
      w.completion * r.completion_rate +
      w.consistency * r.consistency +
      w.severity * (1 - r.failure_severity)) /
    total
  );
}

/** "50,20,20,10" -> weights. Anything malformed falls back to the defaults, never throws. */
export function parseWeights(s: string | null): Weights {
  if (!s) return { ...DEFAULT_WEIGHTS };
  const parts = s.split(",").map(Number);
  if (parts.length !== KEYS.length || parts.some((x) => !Number.isFinite(x) || x < 0 || x > 100))
    return { ...DEFAULT_WEIGHTS };
  if (parts.every((x) => x === 0)) return { ...DEFAULT_WEIGHTS };
  return Object.fromEntries(KEYS.map((k, i) => [k, Math.round(parts[i]!)])) as Weights;
}

export const formatWeights = (w: Weights) => KEYS.map((k) => w[k]).join(",");
export const isDefault = (w: Weights) => KEYS.every((k) => w[k] === DEFAULT_WEIGHTS[k]);
