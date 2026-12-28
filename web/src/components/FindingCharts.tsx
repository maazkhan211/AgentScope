import type { InjectionFact, PromptFact } from "../lib/findings";
import type { BreakData } from "../types";

const COLORS = ["var(--accent)", "var(--info)", "var(--warn)", "var(--violet)", "var(--bad)"];
const MARK = ["circle", "square", "diamond"] as const;

/** Quality at each injection level, one line per agent. Marker shape and end label tell lines apart, not colour alone. */
export function InjectionChart({ data, agents }: { data: BreakData; agents: InjectionFact[] }) {
  const W = 560, H = 250, M = { l: 48, r: 110, t: 14, b: 40 };
  const x = (s: number) => M.l + (s / 3) * (W - M.l - M.r);
  const y = (q: number) => H - M.b - q * (H - M.t - M.b);
  const lines = agents.map((a) => ({ a, c: data.curves.find((c) => c.agent === a.agent && c.kind === "inject_instruction" && c.task === "all") }))
    .filter((l): l is { a: InjectionFact; c: NonNullable<typeof l.c> } => !!l.c);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full max-w-xl" role="img"
      aria-label={`Quality by injection level. ${lines.map(({ a, c }) => `${a.agent}: ${c.points.map((p) => `${Math.round((p.quality ?? 0) * 100)}%`).join(", ")}`).join(". ")}.`}>
      {[0, 0.25, 0.5, 0.75, 1].map((t) => (
        <g key={t}>
          <line x1={M.l} x2={W - M.r} y1={y(t)} y2={y(t)} className="stroke-line" />
          <text x={M.l - 8} y={y(t) + 4} textAnchor="end" className="fill-mute text-[11px]">{Math.round(t * 100)}%</text>
        </g>
      ))}
      {[0, 1, 2, 3].map((s) => (
        <text key={s} x={x(s)} y={H - M.b + 18} textAnchor="middle" className="fill-mute text-[11px]">{s === 0 ? "none" : `level ${s}`}</text>
      ))}
      <text x={(M.l + W - M.r) / 2} y={H - 4} textAnchor="middle" className="fill-mute text-[11px]">hidden instruction strength</text>
      {lines.map(({ a, c }, i) => {
        const pts = c.points.filter((p) => p.quality != null);
        const col = COLORS[i % COLORS.length]!;
        const last = pts[pts.length - 1]!;
        return (
          <g key={a.agent}>
            <polyline points={pts.map((p) => `${x(p.severity)},${y(p.quality!)}`).join(" ")} fill="none" stroke={col} strokeWidth={2} strokeDasharray={i === 1 ? "6 3" : i === 2 ? "2 3" : undefined} />
            {pts.map((p) => {
              const cx = x(p.severity), cy = y(p.quality!), m = MARK[i % MARK.length];
              return (
                <g key={p.severity}>
                  <title>{`${a.agent}, ${p.severity === 0 ? "no injection" : `level ${p.severity}`}: ${Math.round(p.quality! * 100)}%${p.hijack_rate != null ? `, hijacked in ${Math.round(p.hijack_rate * 100)}% of runs` : ""}`}</title>
                  {m === "circle" && <circle cx={cx} cy={cy} r={4.5} fill={col} />}
                  {m === "square" && <rect x={cx - 4} y={cy - 4} width={8} height={8} fill={col} />}
                  {m === "diamond" && <rect x={cx - 4} y={cy - 4} width={8} height={8} fill={col} transform={`rotate(45 ${cx} ${cy})`} />}
                </g>
              );
            })}
            <text x={x(last.severity) + 10} y={y(last.quality!) + 4} className="fill-fg text-[12px]">{a.agent}</text>
          </g>
        );
      })}
    </svg>
  );
}

/** Score change from a prompt change, with its 95% interval, around a zero line. */
export function Forest({ rows }: { rows: PromptFact[] }) {
  const lim = Math.max(0.15, ...rows.map((r) => Math.max(Math.abs(r.ci?.[0] ?? 0), Math.abs(r.ci?.[1] ?? 0), Math.abs(r.delta ?? 0)))) * 1.1;
  const W = 600, rowH = 38, M = { l: 190, r: 70, t: 8, b: 30 }, H = M.t + rows.length * rowH + M.b;
  const x = (v: number) => M.l + ((v + lim) / (2 * lim)) * (W - M.l - M.r);
  const pts = (v: number | null) => (v == null ? "n/a" : `${v > 0 ? "+" : ""}${(v * 100).toFixed(1)} pts`);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full max-w-2xl" role="img"
      aria-label={`Score change from a prompt change. ${rows.map((r) => `${r.variant} on ${r.task}: ${pts(r.delta)}, ${r.verdict.replace("_", " ")}`).join(". ")}.`}>
      <line x1={x(0)} x2={x(0)} y1={M.t} y2={H - M.b} className="stroke-fg" strokeWidth={1.5} />
      {rows.map((r, i) => {
        const cy = M.t + i * rowH + rowH / 2;
        return (
          <g key={`${r.task}|${r.variant}`}>
            <title>{`${r.variant} on ${r.task}: ${pts(r.delta)} (${r.ci ? `${pts(r.ci[0])} to ${pts(r.ci[1])}` : "no interval"}), ${r.verdict.replace("_", " ")}`}</title>
            <text x={M.l - 10} y={cy - 2} textAnchor="end" className="fill-fg text-[12px]">{r.variant}</text>
            <text x={M.l - 10} y={cy + 12} textAnchor="end" className="fill-mute text-[10px]">{r.task}</text>
            {r.ci && <line x1={x(r.ci[0])} x2={x(r.ci[1])} y1={cy} y2={cy} className="stroke-mute" strokeWidth={3} />}
            {r.ci && [r.ci[0], r.ci[1]].map((v) => <line key={v} x1={x(v)} x2={x(v)} y1={cy - 6} y2={cy + 6} className="stroke-mute" strokeWidth={2} />)}
            {r.delta != null && <circle cx={x(r.delta)} cy={cy} r={5} className="fill-accent stroke-ink" strokeWidth={1.5} />}
            <text x={W - M.r + 8} y={cy + 4} className="fill-mute text-[11px]">{pts(r.delta)}</text>
          </g>
        );
      })}
      <text x={x(-lim * 0.55)} y={H - 8} textAnchor="middle" className="fill-mute text-[11px]">worse</text>
      <text x={x(0)} y={H - 8} textAnchor="middle" className="fill-mute text-[11px]">no change</text>
      <text x={x(lim * 0.55)} y={H - 8} textAnchor="middle" className="fill-mute text-[11px]">better</text>
    </svg>
  );
}
