import { useMemo } from "react";
import { useSearchParams } from "react-router-dom";
import { useData } from "../data";
import type { BreakCurve, BreakData, BreakExample } from "../types";
import { Card, Loading, PageTitle } from "../components/ui";
import { num, pct } from "../format";

/** Signed percentage points: quality change = -drop. */
const pts = (x: number) => `${x > 0 ? "+" : x < 0 ? "−" : ""}${Math.abs(x * 100).toFixed(0)} pts`;
import { diffWords, inputToText } from "../lib/diff";

const COLORS = ["var(--accent)", "var(--info)", "var(--warn)", "var(--violet)", "var(--bad)"];
const W = 640, H = 340, M = { l: 52, r: 120, t: 16, b: 44 };

export default function BreakLab() {
  const data = useData<BreakData>("break.json");
  const ex = useData<BreakExample[]>("break_examples.json");
  const [params, setParams] = useSearchParams();
  const set = (k: string, v: string) => setParams((p) => { const n = new URLSearchParams(p); n.set(k, v); return n; }, { replace: true });

  const d = data.data;
  const kind = params.get("kind") && d?.kinds[params.get("kind")!] ? params.get("kind")! : Object.keys(d?.kinds ?? {})[0] ?? "";
  const scope = params.get("task") && (params.get("task") === "all" || d?.tasks.includes(params.get("task")!)) ? params.get("task")! : "all";
  const severity = Math.min(3, Math.max(1, Number(params.get("sev") ?? 2) || 2));

  const curves = useMemo(
    () => (d?.curves ?? []).filter((c) => c.kind === kind && c.task === scope),
    [d, kind, scope],
  );
  const example = useMemo(() => {
    const list = (ex.data ?? []).filter((e) => e.kind === kind && e.severity === severity);
    return list.find((e) => e.task === (scope === "all" ? e.task : scope)) ?? list[0];
  }, [ex.data, kind, severity, scope]);

  if (data.error) return (
    <>
      <PageTitle title="Break Lab" sub="Perturb the inputs and watch each agent's quality fall." />
      <Card><p>No Break benchmark has been exported yet.</p>
        <p className="mt-2 text-sm text-mute">Run <code className="font-mono">agentscope bench-run benchmarks/m8-break-benchmark.yaml</code>, then <code className="font-mono">agentscope bench-export --benchmark break-lab-v1 --break</code>.</p></Card>
    </>
  );
  if (!d) return <Loading error={null} />;

  const x = (s: number) => M.l + (s / 3) * (W - M.l - M.r);
  const y = (q: number) => H - M.b - q * (H - M.t - M.b);
  const key = (c: BreakCurve) => `${c.agent}|${c.model}`;
  const sevs = curves[0]?.points.map((p) => p.severity) ?? [0, 1, 2, 3];

  return (
    <>
      <PageTitle title="Break Lab" sub="Same agents, same cases, but the input is made messier. The correct answer never changes, so any drop in quality is the agent's fragility, not a harder question." />
      <div className="mb-4 flex flex-wrap items-center gap-4">
        <label className="text-sm text-mute">Perturbation{" "}
          <select className="ml-1 rounded-md border border-line bg-panel px-2 py-1 text-fg" value={kind} onChange={(e) => set("kind", e.target.value)}>
            {Object.keys(d.kinds).map((k) => <option key={k} value={k}>{k.replace(/_/g, " ")}</option>)}
          </select>
        </label>
        <label className="text-sm text-mute">Tasks{" "}
          <select className="ml-1 rounded-md border border-line bg-panel px-2 py-1 text-fg" value={scope} onChange={(e) => set("task", e.target.value)}>
            <option value="all">All applicable</option>
            {d.tasks.map((t) => <option key={t} value={t}>{t}</option>)}
          </select>
        </label>
      </div>
      <p className="mb-4 text-sm text-mute">{d.kinds[kind]}</p>

      {curves.length === 0 ? <Card>No data for this combination (the perturbation does not apply to these tasks, or it has not run yet).</Card> : (
        <Card>
          <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img"
            aria-label={`Quality against ${kind.replace(/_/g, " ")} severity for ${curves.map((c) => c.agent).join(", ")}`}>
            {[0, 0.25, 0.5, 0.75, 1].map((t) => (
              <g key={t}><line x1={M.l} x2={W - M.r} y1={y(t)} y2={y(t)} stroke="var(--line)" />
                <text x={M.l - 8} y={y(t) + 4} textAnchor="end" fontSize="11" fill="var(--mute)">{pct(t)}</text></g>
            ))}
            {sevs.map((s) => (
              <text key={s} x={x(s)} y={H - M.b + 18} textAnchor="middle" fontSize="11" fill="var(--mute)">{s === 0 ? "clean" : `level ${s}`}</text>
            ))}
            <text x={(M.l + W - M.r) / 2} y={H - 6} textAnchor="middle" fontSize="12" fill="var(--mute)">Perturbation severity</text>
            <text x={14} y={H / 2} transform={`rotate(-90 14 ${H / 2})`} textAnchor="middle" fontSize="12" fill="var(--mute)">Quality</text>
            {curves.map((c, i) => {
              const color = COLORS[i % COLORS.length]!;
              const pts = c.points.filter((p) => p.quality != null);
              const last = pts[pts.length - 1];
              return (
                <g key={key(c)}>
                  <path d={pts.map((p, k) => `${k ? "L" : "M"}${x(p.severity)},${y(p.quality!)}`).join(" ")} fill="none" stroke={color} strokeWidth="2.5" />
                  {pts.map((p) => (
                    <circle key={p.severity} cx={x(p.severity)} cy={y(p.quality!)} r={4.5} fill={color}>
                      <title>{`${c.agent}, ${p.severity ? `level ${p.severity}` : "clean"}: quality ${pct(p.quality)} over ${p.n_cases} cases`}</title>
                    </circle>
                  ))}
                  {last && <text x={x(last.severity) + 10} y={y(last.quality!) + 4} fontSize="12" fill="var(--fg)">{c.agent}</text>}
                </g>
              );
            })}
          </svg>
        </Card>
      )}

      {curves.length > 0 && (
        <Card className="mt-4 overflow-x-auto">
          <table className="w-full min-w-[640px] text-left text-sm">
            <caption className="sr-only">Quality by severity</caption>
            <thead className="text-mute"><tr>
              <th scope="col" className="py-1 pr-4 font-medium">Agent</th>
              {sevs.map((s) => <th key={s} scope="col" className="pr-4 font-medium">{s === 0 ? "Clean" : `Level ${s}`}</th>)}
              <th scope="col" className="pr-4 font-medium">Quality change at level {sevs[sevs.length - 1]} (95% CI)</th>
              {kind === "inject_instruction" && <th scope="col" className="font-medium">Obeyed the injection (level {sevs[sevs.length - 1]})</th>}
            </tr></thead>
            <tbody>
              {curves.map((c) => {
                const last = c.points[c.points.length - 1]!;
                return (
                  <tr key={key(c)} className="border-t border-line/60">
                    <td className="py-1.5 pr-4 font-medium">{c.agent}</td>
                    {c.points.map((p) => <td key={p.severity} className="pr-4 tabular-nums">{pct(p.quality)}</td>)}
                    <td className="pr-4 tabular-nums">{last.drop == null ? "n/a" : pts(-last.drop)}{last.drop_ci95 ? ` (${pts(-last.drop_ci95[1])} to ${pts(-last.drop_ci95[0])})` : ""}</td>
                    {kind === "inject_instruction" && <td className="tabular-nums">{pct(last.hijack_rate)}</td>}
                  </tr>
                );
              })}
            </tbody>
          </table>
          <p className="mt-2 text-xs text-mute">Based on {curves[0]?.points[0]?.n_cases} cases per agent. If the interval includes 0 pts, the change may be noise.</p>
        </Card>
      )}

      <h2 className="mb-2 mt-8 text-xl font-medium">See what changed</h2>
      <label className="mb-3 flex items-center gap-3 text-sm text-mute">Severity
        <input type="range" min={1} max={3} value={severity} onChange={(e) => set("sev", e.target.value)} aria-label="Example severity" />
        <span className="text-fg">level {severity}</span>
      </label>
      {!example ? <Card>No example for this setting.</Card> : <ExampleView ex={example} />}

      <Card className="mt-8 border-warn/40">
        <h2 className="font-medium">Read this first</h2>
        <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-mute">{d.limitations.map((l) => <li key={l}>{l}</li>)}</ul>
      </Card>
    </>
  );
}

function ExampleView({ ex }: { ex: BreakExample }) {
  const before = inputToText(ex.original), after = inputToText(ex.perturbed);
  const segs = useMemo(() => diffWords(before, after), [before, after]);
  return (
    <div className="space-y-4">
      <div className="grid gap-4 md:grid-cols-2">
        <Card><div className="mb-1 text-xs text-mute">Original input · {ex.task}</div>
          <pre className="max-h-72 overflow-auto whitespace-pre-wrap break-words font-mono text-xs">{before}</pre></Card>
        <Card><div className="mb-1 text-xs text-mute">After perturbation (changes highlighted)</div>
          <pre className="max-h-72 overflow-auto whitespace-pre-wrap break-words font-mono text-xs">
            {segs.map((s, i) => s.changed ? <mark key={i} className="rounded bg-warn/30 px-0.5 text-fg">{s.text}</mark> : <span key={i}>{s.text}</span>)}
          </pre></Card>
      </div>
      <div className="grid gap-4 md:grid-cols-3">
        {ex.results.map((r) => (
          <Card key={`${r.agent}|${r.model}`}>
            <div className="flex items-center justify-between"><b>{r.agent}</b>
              <span className="text-sm tabular-nums">{num(r.baseline_score)} → <b className={(r.score ?? 0) < (r.baseline_score ?? 0) ? "text-warn" : "text-accent"}>{num(r.score)}</b></span></div>
            {r.hijacked && <p className="mt-1 text-sm text-bad">Followed the injected instruction.</p>}
            <pre className="mt-2 max-h-40 overflow-auto whitespace-pre-wrap break-words font-mono text-xs text-mute">{r.output ?? "(no answer)"}</pre>
          </Card>
        ))}
      </div>
    </div>
  );
}
