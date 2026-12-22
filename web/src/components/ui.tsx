import type { ReactNode } from "react";
import { pct } from "../format";

export function Card({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <div className={`rounded-xl border border-line bg-panel p-5 ${className}`}>{children}</div>;
}

export function Loading({ error }: { error: string | null }) {
  if (error)
    return (
      <Card className="border-bad/50" >
        <p role="alert" className="text-bad">Could not load data: {error}</p>
        <p className="mt-2 text-sm text-mute">Run <code className="font-mono">agentscope bench-export</code> to generate it.</p>
      </Card>
    );
  return <p className="text-mute" aria-busy="true">Loading…</p>;
}

/** Score bar with a confidence-interval whisker. The text value is always shown, never colour alone. */
export function ScoreBar({ value, ci }: { value: number | null; ci: [number, number] | null }) {
  if (value == null) return <span className="text-mute">n/a</span>;
  return (
    <div className="flex items-center gap-3">
      <div
        className="relative h-2.5 w-36 rounded-full bg-line"
        role="img"
        aria-label={`${pct(value)}${ci ? `, 95% interval ${pct(ci[0])} to ${pct(ci[1])}` : ""}`}
      >
        <div className="absolute inset-y-0 left-0 rounded-full bg-accent" style={{ width: `${value * 100}%` }} />
        {ci && (
          <div
            className="absolute top-1/2 h-4 -translate-y-1/2 rounded-sm border-x-2 border-white/80 bg-white/20"
            style={{ left: `${ci[0] * 100}%`, width: `${Math.max((ci[1] - ci[0]) * 100, 0.5)}%` }}
          />
        )}
      </div>
      <span className="w-12 font-mono text-sm tabular-nums">{pct(value)}</span>
    </div>
  );
}

const STATUS: Record<string, string> = {
  success: "text-accent", failed: "text-warn", error: "text-bad", timeout: "text-warn",
};
export function StatusPill({ status }: { status: string }) {
  return <span className={`rounded-full border border-line px-2 py-0.5 text-xs ${STATUS[status] ?? "text-mute"}`}>{status}</span>;
}

export function PageTitle({ title, sub }: { title: string; sub?: string }) {
  return (
    <header className="mb-6">
      <h1 className="text-3xl font-semibold tracking-tight">{title}</h1>
      {sub && <p className="mt-2 max-w-3xl text-mute">{sub}</p>}
    </header>
  );
}
