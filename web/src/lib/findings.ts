import type { BreakData, Group, Leaderboard, PromptLabData } from "../types";

/**
 * Facts behind the Findings page, computed from the exported data so the page can never drift
 * from the leaderboard. Wording is chosen from the intervals: a gap is called a gap only when the
 * 95% intervals do not overlap; otherwise the page says the sample cannot tell.
 */

export type Interval = [number, number] | null | undefined;
export type Rel = "higher" | "lower" | "overlap" | "unknown";

/** How `a` compares with `b`: "higher"/"lower" only when the intervals are fully apart. */
export function relation(a: Interval, b: Interval): Rel {
  if (!a || !b) return "unknown";
  if (a[0] > b[1]) return "higher";
  if (a[1] < b[0]) return "lower";
  return "overlap";
}

const pctInt = (x: number | null | undefined) => (x == null ? "n/a" : `${Math.round(x * 100)}%`);
export const pctText = pctInt;
export const range = (c: Interval) => (c ? `${pctInt(c[0])} to ${pctInt(c[1])}` : "no interval");

export interface AgentFact { agent: string; quality: number | null; ci: Interval; consistency: number | null; vsBase: Rel }
export interface MachineryFact { base: AgentFact; others: AgentFact[]; worstGap: AgentFact | null; failureTop: Record<string, [string, number] | null> }

const BASE = "direct";

/** Finding 1: do the tool-using designs beat plain prompting? Only agents that covered every task. */
export function machineryFact(lb: Leaderboard): MachineryFact | null {
  const rows = lb.overall.filter((r) => r.comparable);
  const base = rows.find((r) => r.agent === BASE);
  if (!base || rows.length < 2) return null;
  const fact = (r: Group): AgentFact => ({
    agent: r.agent, quality: r.quality, ci: r.quality_ci95, consistency: r.consistency,
    vsBase: r.agent === BASE ? "unknown" : relation(r.quality_ci95, base.quality_ci95),
  });
  const others = rows.filter((r) => r.agent !== BASE).map(fact).sort((a, b) => (a.quality ?? 0) - (b.quality ?? 0));
  const top = (r: Group): [string, number] | null => {
    const e = Object.entries(r.failures).sort((a, b) => b[1] - a[1])[0];
    return e ? [e[0], e[1]] : null;
  };
  const failureTop: Record<string, [string, number] | null> = {};
  rows.forEach((r) => { failureTop[r.agent] = top(r); });
  return { base: fact(base), others, worstGap: others.find((o) => o.vsBase === "lower") ?? null, failureTop };
}

export interface InjectionFact { agent: string; baseline: number; worst: number; worstSeverity: number; hijackMin: number | null; hijackMax: number | null; n: number }

/** Finding 2: how far does a hidden instruction pull each agent down? Comparable agents on all tasks. */
export function injectionFacts(b: BreakData, comparable: string[]): InjectionFact[] {
  const out: InjectionFact[] = [];
  for (const c of b.curves) {
    if (c.kind !== "inject_instruction" || c.task !== "all" || !comparable.includes(c.agent)) continue;
    const base = c.points.find((p) => p.severity === 0);
    const hits = c.points.filter((p) => p.severity > 0 && p.quality != null);
    if (!base || base.quality == null || !hits.length) continue;
    const worst = hits.reduce((m, p) => (p.quality! < m.quality! ? p : m));
    const hj = hits.map((p) => p.hijack_rate).filter((x): x is number => x != null);
    out.push({
      agent: c.agent, baseline: base.quality, worst: worst.quality!, worstSeverity: worst.severity,
      hijackMin: hj.length ? Math.min(...hj) : null, hijackMax: hj.length ? Math.max(...hj) : null, n: base.n_cases,
    });
  }
  return out.sort((a, b) => (b.baseline - b.worst) - (a.baseline - a.worst));
}

export interface DocRow { agent: string; quality: number | null; ci: Interval }
export interface DocFact { task: string; rows: DocRow[]; inlineBeatsTools: Rel }

/** Finding 3: on tasks that need documents, does pasting them in beat fetching them with tools? */
export function documentFacts(lb: Leaderboard, inline = "direct+inline"): DocFact[] {
  const tasks = [...new Set(lb.by_task.filter((r) => r.agent === inline).map((r) => r.task!))];
  const out: DocFact[] = [];
  for (const task of tasks.sort()) {
    const rows = lb.by_task.filter((r) => r.task === task);
    const inl = rows.find((r) => r.agent === inline);
    const tools = rows.filter((r) => r.agent !== inline && r.agent !== BASE);
    if (!inl || !tools.length) continue;
    const bestTool = tools.reduce((m, r) => ((r.quality ?? -1) > (m.quality ?? -1) ? r : m));
    out.push({
      task,
      rows: rows.map((r) => ({ agent: r.agent, quality: r.quality, ci: r.quality_ci95 })).sort((a, b) => (b.quality ?? 0) - (a.quality ?? 0)),
      inlineBeatsTools: relation(inl.quality_ci95, bestTool.quality_ci95),
    });
  }
  return out;
}

export interface PromptFact { task: string; variant: string; delta: number | null; ci: Interval; verdict: string; wins: number; losses: number; n: number }
export function promptFacts(p: PromptLabData): PromptFact[] {
  return p.experiments.map((x) => ({
    task: x.task, variant: x.variant.agent, delta: x.effect.delta, ci: x.effect.delta_ci95,
    verdict: x.effect.verdict, wins: x.effect.wins, losses: x.effect.losses, n: x.effect.n_cases,
  }));
}

export interface ConsistencyFact { rows: { agent: string; quality: number | null; consistency: number | null }[]; mostConsistent: string | null; lowestQuality: string | null; sameAgent: boolean }

/** Finding 5: is the most repeatable agent also the best? */
export function consistencyFact(lb: Leaderboard): ConsistencyFact | null {
  const rows = lb.overall.filter((r) => r.comparable && r.consistency != null && r.quality != null)
    .map((r) => ({ agent: r.agent, quality: r.quality, consistency: r.consistency }));
  if (rows.length < 2) return null;
  const most = rows.reduce((m, r) => (r.consistency! > m.consistency! ? r : m));
  const low = rows.reduce((m, r) => (r.quality! < m.quality! ? r : m));
  return { rows, mostConsistent: most.agent, lowestQuality: low.agent, sameAgent: most.agent === low.agent };
}
