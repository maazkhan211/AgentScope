import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useData } from "../data";
import type { PortfolioData, PortfolioRow, RunIndexRow } from "../types";
import { Card, Loading, PageTitle, ScoreBar, StatusPill } from "../components/ui";
import { ms, pct } from "../format";

export default function Portfolio() {
  const { data, error } = useData<PortfolioData>("portfolio.json");
  const idx = useData<RunIndexRow[]>("portfolio/index.json");
  if (error)
    return (
      <>
        <PageTitle title="Portfolio" sub="The maker's own agents, benchmarked like any other." />
        <Card><p>Not exported yet.</p>
          <p className="mt-2 text-sm text-mute">Run <code className="font-mono">agentscope bench-run benchmarks/m9-portfolio-benchmark.yaml</code>, then <code className="font-mono">agentscope bench-export --benchmark portfolio-v1 --portfolio</code>.</p></Card>
      </>
    );
  if (!data) return <Loading error={null} />;
  const agents = new Map(data.agents.map((a) => [a.label, a]));

  return (
    <>
      <PageTitle
        title="Portfolio: the maker's own agents"
        sub="Three of the repository owner's own projects, run through small adapters next to ordinary baselines, on the same cases and scorers. They are labelled “own work” so you can discount for bias. Their code is checked out at a pinned commit and not modified."
      />
      <div className="mb-6 flex flex-wrap gap-3">
        {data.agents.filter((a) => a.own_work).map((a) => (
          <a key={a.label} href={a.repo ?? "#"} className="rounded-lg border border-line bg-panel px-3 py-2 text-sm hover:border-accent">
            <b>{a.label}</b> <span className="font-mono text-xs text-mute">@{a.commit}</span>
          </a>
        ))}
      </div>
      {data.tasks.map((t) => (
        <TaskTable key={t.id} title={t.title} id={t.id} rows={data.rows.filter((r) => r.task === t.id)} agents={agents} runs={idx.data ?? []} />
      ))}
      <Card className="mt-6 border-warn/40">
        <h2 className="font-medium">How to read this</h2>
        <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-mute">
          <li>{data.benchmark.cases_per_task} cases per task, {data.benchmark.repetitions} repetitions. Small samples: compare the intervals, not just the bars.</li>
          {data.notes.map((n) => <li key={n}>{n}</li>)}
        </ul>
      </Card>
    </>
  );
}

function TaskTable({ title, id, rows, agents, runs }: { title: string; id: string; rows: PortfolioRow[]; agents: Map<string, PortfolioData["agents"][number]>; runs: RunIndexRow[] }) {
  const [open, setOpen] = useState<string | null>(null);
  const sorted = useMemo(() => [...rows].sort((a, b) => (b.quality ?? -1) - (a.quality ?? -1)), [rows]);
  return (
    <section className="mb-8">
      <h2 className="mb-2 text-xl font-medium">{title}</h2>
      <Card className="overflow-x-auto p-0">
        <table className="w-full min-w-[760px] text-left text-sm">
          <caption className="sr-only">{title}</caption>
          <thead className="border-b border-line text-mute"><tr>
            {["Agent", "Model", "Quality (95% CI)", "Completion", "Consistency", "Latency p50", "Why it failed"].map((h) => <th key={h} scope="col" className="px-4 py-3 font-medium">{h}</th>)}
          </tr></thead>
          <tbody>
            {sorted.map((r) => {
              const own = agents.get(r.agent)?.own_work;
              const key = `${id}|${r.agent}`;
              return (
                <tr key={key} className="border-b border-line/60 align-top last:border-0">
                  <td className="px-4 py-3 font-medium">
                    {r.agent}
                    {own && <span className="ml-2 rounded border border-accent/60 px-1.5 py-0.5 text-xs font-normal text-accent">own work</span>}
                    <div><button className="text-xs font-normal text-mute underline" aria-expanded={open === key} onClick={() => setOpen(open === key ? null : key)}>{open === key ? "hide runs" : "show runs"}</button></div>
                    {open === key && (
                      <ul className="mt-2 space-y-1 text-xs font-normal">
                        {runs.filter((x) => x.task === id && x.agent === r.agent).map((x) => (
                          <li key={x.id}><Link className="text-accent underline" to={`/run/${x.id}?src=portfolio`}>case {x.case} · rep {x.repetition + 1}</Link> <StatusPill status={x.status} /> {pct(x.primary)}</li>
                        ))}
                      </ul>
                    )}
                  </td>
                  <td className="px-4 py-3 font-mono text-xs text-mute">{r.model}</td>
                  <td className="px-4 py-3"><ScoreBar value={r.quality} ci={r.quality_ci95} /></td>
                  <td className="px-4 py-3 tabular-nums">{pct(r.completion_rate)}</td>
                  <td className="px-4 py-3 tabular-nums">{pct(r.consistency)}</td>
                  <td className="px-4 py-3 tabular-nums">{ms(r.latency_ms_p50)}</td>
                  <td className="px-4 py-3 text-xs text-mute">
                    {r.failure_details.length ? r.failure_details.map((f, i) => <div key={i}>{f.count}× {f.category.replace(/_/g, " ")}{f.detail ? `: ${f.detail}` : ""}</div>) : "none"}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </Card>
    </section>
  );
}
