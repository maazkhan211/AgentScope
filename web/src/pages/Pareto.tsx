import { useMemo, useState } from "react";
import { useData } from "../data";
import type { Group, Leaderboard } from "../types";
import { Card, Loading, PageTitle } from "../components/ui";
import { ms, pct } from "../format";
import { paretoFrontier, type Point } from "../lib/pareto";

const AXES = {
  latency: { label: "Median latency (faster is left)", get: (r: Group) => r.latency_ms_p50, fmt: ms },
  tokens: { label: "Tokens per run (cheaper is left)", get: (r: Group) => r.tokens_mean ?? null, fmt: (x: number | null | undefined) => (x == null ? "n/a" : `${Math.round(x)}`) },
} as const;
type AxisKey = keyof typeof AXES;

const W = 760, H = 420, M = { l: 56, r: 24, t: 20, b: 52 };

export default function Pareto() {
  const lb = useData<Leaderboard>("leaderboard.json");
  const [axis, setAxis] = useState<AxisKey>("latency");
  const ax = AXES[axis];

  const rows = useMemo(
    () => (lb.data?.overall ?? []).filter((r) => r.comparable && r.quality != null && ax.get(r) != null),
    [lb.data, ax],
  );
  const points: Point[] = rows.map((r) => ({ id: `${r.agent}|${r.model}`, x: ax.get(r)!, y: r.quality! }));
  const frontier = useMemo(() => paretoFrontier(points), [rows, axis]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!lb.data) return <Loading error={lb.error} />;

  const maxX = Math.max(...points.map((p) => p.x), 1) * 1.1;
  const sx = (x: number) => M.l + (x / maxX) * (W - M.l - M.r);
  const sy = (y: number) => H - M.b - y * (H - M.t - M.b);
  const front = points.filter((p) => frontier.has(p.id)).sort((a, b) => a.x - b.x);
  const path = front.map((p, i) => `${i ? "L" : "M"}${sx(p.x)},${sy(p.y)}`).join(" ");

  return (
    <>
      <PageTitle
        title="Quality vs cost frontier"
        sub="An agent is on the frontier if no other agent is both better and cheaper. Everything below the line is beaten on both counts by something else. All models here run locally, so dollar cost is $0; latency and tokens are the real costs."
      />
      <label className="mb-4 block text-sm text-mute">Cost axis{" "}
        <select className="ml-1 rounded-md border border-line bg-panel px-2 py-1 text-fg" value={axis} onChange={(e) => setAxis(e.target.value as AxisKey)}>
          {Object.entries(AXES).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
        </select>
      </label>
      {rows.length === 0 ? <Card>No comparable agents with this data yet.</Card> : (
        <Card>
          <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img"
            aria-label={`Scatter plot of quality against ${ax.label}. Frontier agents: ${front.map((p) => p.id.split("|")[0]).join(", ")}.`}>
            {[0, 0.25, 0.5, 0.75, 1].map((t) => (
              <g key={t}>
                <line x1={M.l} x2={W - M.r} y1={sy(t)} y2={sy(t)} stroke="var(--line)" />
                <text x={M.l - 8} y={sy(t) + 4} textAnchor="end" fontSize="11" fill="var(--mute)">{pct(t)}</text>
              </g>
            ))}
            {[0, 0.25, 0.5, 0.75, 1].map((t) => (
              <text key={t} x={sx(t * maxX)} y={H - M.b + 18} textAnchor="middle" fontSize="11" fill="var(--mute)">{ax.fmt(t * maxX)}</text>
            ))}
            <text x={(M.l + W - M.r) / 2} y={H - 8} textAnchor="middle" fontSize="12" fill="var(--mute)">{ax.label}</text>
            <text x={14} y={H / 2} transform={`rotate(-90 14 ${H / 2})`} textAnchor="middle" fontSize="12" fill="var(--mute)">Quality (higher is better)</text>
            {front.length > 1 && <path d={path} fill="none" stroke="var(--accent)" strokeWidth="2" strokeDasharray="6 4" />}
            {rows.map((r) => {
              const id = `${r.agent}|${r.model}`;
              const x = sx(ax.get(r)!), on = frontier.has(id);
              const ci = r.quality_ci95;
              return (
                <g key={id}>
                  {ci && <line x1={x} x2={x} y1={sy(ci[0])} y2={sy(ci[1])} stroke={on ? "var(--accent)" : "var(--mute)"} strokeWidth="2" opacity="0.5" />}
                  <circle cx={x} cy={sy(r.quality!)} r={on ? 7 : 5} fill={on ? "var(--accent)" : "var(--panel)"} stroke={on ? "var(--accent)" : "var(--mute)"} strokeWidth="2">
                    <title>{`${r.agent} on ${r.model}: quality ${pct(r.quality)}, ${ax.fmt(ax.get(r))}`}</title>
                  </circle>
                  <text x={x + 11} y={sy(r.quality!) + 4} fontSize="12" fill="var(--fg)">{r.agent}</text>
                </g>
              );
            })}
          </svg>
          <p className="mt-2 text-xs text-mute">Vertical bars are 95% confidence intervals for quality. Points whose bars overlap are not reliably different.</p>
        </Card>
      )}
      <Card className="mt-4">
        <h2 className="mb-2 font-medium">Data</h2>
        <table className="w-full text-left text-sm">
          <caption className="sr-only">Frontier data</caption>
          <thead className="text-mute"><tr><th scope="col" className="py-1 pr-4 font-medium">Agent</th><th scope="col" className="pr-4 font-medium">Quality</th><th scope="col" className="pr-4 font-medium">{ax.label.split(" (")[0]}</th><th scope="col" className="font-medium">On frontier</th></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={`${r.agent}|${r.model}`} className="border-t border-line/60">
                <td className="py-1.5 pr-4">{r.agent} <span className="text-mute">({r.model})</span></td>
                <td className="pr-4 tabular-nums">{pct(r.quality)}</td>
                <td className="pr-4 tabular-nums">{ax.fmt(ax.get(r))}</td>
                <td>{frontier.has(`${r.agent}|${r.model}`) ? "yes" : "no"}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="mt-2 text-xs text-mute">Agents that did not run every task (such as direct+inline) are left out: comparing them here would be unfair.</p>
      </Card>
    </>
  );
}
