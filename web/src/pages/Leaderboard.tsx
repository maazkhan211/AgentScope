import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useData } from "../data";
import type { FailuresFile, Group, Leaderboard } from "../types";
import { Card, Loading, PageTitle, ScoreBar } from "../components/ui";
import { ms, num, pct } from "../format";
import { WeightPanel } from "../components/WeightPanel";
import { formatWeights, isDefault, parseWeights, reliability, type Weights } from "../lib/reliability";

type SortKey = "reliability" | "quality" | "consistency" | "latency";

export default function LeaderboardPage() {
  const lb = useData<Leaderboard>("leaderboard.json");
  const fail = useData<FailuresFile>("failures.json");
  const [task, setTask] = useState("overall");
  const [sort, setSort] = useState<SortKey>("reliability");
  const [params, setParams] = useSearchParams();
  const weights = useMemo(() => parseWeights(params.get("w")), [params]);
  const setWeights = (w: Weights) =>
    setParams(
      (p) => {
        const n = new URLSearchParams(p);
        if (isDefault(w)) n.delete("w");
        else n.set("w", formatWeights(w));
        return n;
      },
      { replace: true },
    );

  const tasks = useMemo(() => [...new Set(lb.data?.by_task.map((r) => r.task!) ?? [])].sort(), [lb.data]);
  const rows = useMemo(() => {
    if (!lb.data) return [];
    const src: Group[] = task === "overall" ? lb.data.overall : lb.data.by_task.filter((r) => r.task === task);
    const rel = (r: Group) => reliability(r, weights);
    const key = (r: Group) =>
      sort === "latency" ? -(r.latency_ms_p50 ?? Infinity) : sort === "reliability" ? (rel(r) ?? -1) : (r[sort] ?? -1);
    return [...src].sort((a, b) => Number(b.comparable !== false) - Number(a.comparable !== false) || key(b) - key(a));
  }, [lb.data, task, sort, weights]);

  if (!lb.data) return <Loading error={lb.error} />;
  const sev = fail.data?.severity ?? {};

  return (
    <>
      <PageTitle
        title="Leaderboard"
        sub="Reliability combines quality, completion, consistency and failure severity. The bar shows quality with its 95% confidence interval: overlapping intervals mean no real difference."
      />
      <WeightPanel weights={weights} onChange={setWeights} />
      <div className="mb-4 flex flex-wrap gap-4">
        <label className="text-sm text-mute">Task{" "}
          <select className="ml-1 rounded-md border border-line bg-panel px-2 py-1 text-fg" value={task} onChange={(e) => setTask(e.target.value)}>
            <option value="overall">Overall (all tasks)</option>
            {tasks.map((t) => <option key={t} value={t}>{t}</option>)}
          </select>
        </label>
        <label className="text-sm text-mute">Sort by{" "}
          <select className="ml-1 rounded-md border border-line bg-panel px-2 py-1 text-fg" value={sort} onChange={(e) => setSort(e.target.value as SortKey)}>
            <option value="reliability">Reliability</option>
            <option value="quality">Quality</option>
            <option value="consistency">Consistency</option>
            <option value="latency">Latency (fastest)</option>
          </select>
        </label>
      </div>
      <Card className="overflow-x-auto p-0">
        <table className="w-full min-w-[820px] text-left text-sm">
          <caption className="sr-only">Agent leaderboard</caption>
          <thead className="border-b border-line text-mute">
            <tr>
              {["#", "Agent", "Model", "Quality (95% CI)", "Reliability", "Consistency", "Completion", "Latency p50", "Top failures"].map((h) => (
                <th key={h} scope="col" className="px-4 py-3 font-medium">{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => {
              const partial = r.comparable === false;
              const top = Object.entries(r.failures).sort((a, b) => b[1] - a[1]).slice(0, 2);
              return (
                <tr key={`${r.agent}|${r.model}`} className="border-b border-line/60 last:border-0">
                  <td className="px-4 py-3 text-mute tabular-nums">{partial ? "–" : i + 1}</td>
                  <td className="px-4 py-3 font-medium">
                    {r.agent}
                    {partial && <span className="ml-2 rounded border border-line px-1.5 py-0.5 text-xs font-normal text-warn" title={`Only covers: ${r.tasks_covered?.join(", ")}. Not ranked against agents that ran every task.`}>partial coverage</span>}
                  </td>
                  <td className="px-4 py-3 font-mono text-xs text-mute">{r.model}</td>
                  <td className="px-4 py-3"><ScoreBar value={r.quality} ci={r.quality_ci95} /></td>
                  <td className="px-4 py-3 tabular-nums">{pct(reliability(r, weights))}</td>
                  <td className="px-4 py-3 tabular-nums">{pct(r.consistency)}</td>
                  <td className="px-4 py-3 tabular-nums">{pct(r.completion_rate)}</td>
                  <td className="px-4 py-3 tabular-nums">{ms(r.latency_ms_p50)}</td>
                  <td className="px-4 py-3 text-mute">
                    {top.length ? top.map(([k, n]) => (
                      <span key={k} className="mr-2 whitespace-nowrap" title={`severity ${num(sev[k] ?? null, 1)}`}>{k.replace(/_/g, " ")} ×{n}</span>
                    )) : "none"}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </Card>
      <p className="mt-3 text-sm text-mute">
        Pick a task above for per-task results, or open the <Link className="text-accent underline" to="/arena">Arena</Link> to watch the same case run through every agent.
      </p>
    </>
  );
}
