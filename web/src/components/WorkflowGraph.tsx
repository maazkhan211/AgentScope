import { useMemo, useState } from "react";
import type { Span } from "../types";
import { buildGraph, type GNode } from "../lib/graph";
import { ms } from "../format";

const short = (s: string, n: number) => (s.length > n ? `${s.slice(0, n - 1)}…` : s);

function describe(n: GNode): string {
  const parts = [n.kind === "tool" ? "Tool call" : "Step", n.label, `status ${n.status}`];
  if (n.durationMs != null) parts.push(ms(n.durationMs));
  if (n.llmCalls) parts.push(`${n.tokensIn} tokens in, ${n.tokensOut} out`);
  return parts.join(", ");
}

/** The agent's control flow for one run: steps left to right, tool calls under the step that made them. */
export function WorkflowGraph({ spans, upToSeq }: { spans: Span[]; upToSeq?: number }) {
  const g = useMemo(() => buildGraph(spans), [spans]);
  const [active, setActive] = useState<GNode | null>(null);
  if (!g.nodes.length) return <p className="text-sm text-mute">No steps recorded for this run.</p>;
  const byId = new Map(g.nodes.map((n) => [n.id, n]));
  const later = (n: GNode) => upToSeq != null && n.seq > upToSeq; // not reached yet in a replay

  return (
    <div>
      <div className="overflow-x-auto rounded-lg border border-line bg-panel">
        <svg
          width={g.width} height={g.height} viewBox={`0 0 ${g.width} ${g.height}`}
          role="group" aria-label="Workflow graph of this run. Each box is a step or a tool call; arrows show the order."
          className="block"
        >
          <defs>
            <marker id="wf-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
              <path d="M0,0 L10,5 L0,10 z" className="fill-mute" />
            </marker>
          </defs>
          {g.edges.map((e) => {
            const a = byId.get(e.from)!, b = byId.get(e.to)!;
            const d = e.kind === "handoff"
              ? `M${a.x + a.w},${a.y + a.h / 2} L${b.x - 2},${b.y + b.h / 2}`
              : `M${a.x + a.w / 2},${a.y + a.h} L${b.x + b.w / 2},${b.y - 2}`;
            return <path key={`${e.from}-${e.to}`} d={d} opacity={later(a) || later(b) ? 0.2 : 1} className="fill-none stroke-mute" strokeWidth={1.5} strokeDasharray={e.kind === "tool" ? "4 3" : undefined} markerEnd="url(#wf-arrow)" />;
          })}
          {g.nodes.map((n) => {
            const bad = n.status !== "ok";
            const on = active?.id === n.id;
            return (
              <g
                key={n.id} tabIndex={0} role="img" aria-label={later(n) ? `${describe(n)} (not reached yet in the replay)` : describe(n)}
                onMouseEnter={() => setActive(n)} onFocus={() => setActive(n)}
                onMouseLeave={() => setActive((c) => (c?.id === n.id ? null : c))}
                onBlur={() => setActive((c) => (c?.id === n.id ? null : c))}
                opacity={later(n) ? 0.25 : 1} className="cursor-default outline-none"
              >
                <rect
                  x={n.x} y={n.y} width={n.w} height={n.h} rx={8}
                  className={`${bad ? "stroke-bad" : n.kind === "tool" ? "stroke-accent" : "stroke-line"} fill-ink`}
                  strokeWidth={on ? 3 : 1.5} strokeDasharray={n.kind === "tool" ? "5 3" : undefined}
                />
                <text x={n.x + 10} y={n.y + 20} className="fill-fg text-[13px] font-medium">{bad ? "✕ " : ""}{short(n.label, 17)}</text>
                <text x={n.x + 10} y={n.y + n.h - 10} className="fill-mute text-[11px]">
                  {n.kind === "tool" ? "tool call" : n.llmCalls ? `${n.tokensIn + n.tokensOut} tok` : "step"}{n.durationMs != null ? ` · ${ms(n.durationMs)}` : ""}
                </text>
              </g>
            );
          })}
        </svg>
      </div>
      <p className="mt-2 min-h-[2.5rem] text-sm text-mute" aria-live="polite">
        {active ? (
          <>
            <b className="text-fg">{active.label}</b> ({active.kind === "tool" ? "tool call" : "step"}, status <b className={active.status === "ok" ? "" : "text-bad"}>{active.status}</b>
            {active.durationMs != null && <>, {ms(active.durationMs)}</>}
            {active.llmCalls > 0 && <>, {active.llmCalls} model call{active.llmCalls > 1 ? "s" : ""}: {active.tokensIn} tokens in, {active.tokensOut} out</>})
            {active.error && <span className="text-bad"> · {active.error}</span>}
          </>
        ) : "Hover or focus a box to see its time, tokens and status. Dashed boxes are tool calls."}
        {g.hidden > 0 && <span> · {g.hidden} more steps not drawn (see the trace below).</span>}
      </p>
    </div>
  );
}
