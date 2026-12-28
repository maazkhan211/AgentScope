import type { Span } from "../types";

export interface GNode {
  id: string; kind: "step" | "tool" | "other"; label: string; status: string;
  x: number; y: number; w: number; h: number;
  durationMs: number | null; tokensIn: number; tokensOut: number; llmCalls: number;
  error: string | null; seq: number;
}
export interface GEdge { from: string; to: string; kind: "handoff" | "tool" }
export interface Graph { nodes: GNode[]; edges: GEdge[]; width: number; height: number; hidden: number }

export const NODE_W = 132;
export const NODE_H = 52;
const GAP_X = 44;
const GAP_Y = 36;
const PAD = 12;
export const MAX_STEPS = 24;

/**
 * Turn a run's spans into a workflow graph: one node per top-level step (plan, execute, react_2…),
 * a smaller node under it for each tool it called, and a "handoff" edge from each step to the next.
 * LLM calls are folded into their step's metrics rather than drawn, so the picture shows the
 * agent's control flow, not every request. Pure and deterministic; never throws on odd input.
 */
export function buildGraph(spans: Span[]): Graph {
  const byId = new Map(spans.map((s) => [s.id, s]));
  const kids = new Map<string, Span[]>();
  const roots: Span[] = [];
  for (const s of [...spans].sort((a, b) => a.seq - b.seq)) {
    // A span whose parent is missing (or itself) is treated as top level instead of dropped.
    if (s.parent && s.parent !== s.id && byId.has(s.parent)) {
      const list = kids.get(s.parent) ?? [];
      list.push(s);
      kids.set(s.parent, list);
    } else roots.push(s);
  }
  const shown = roots.slice(0, MAX_STEPS);
  const nodes: GNode[] = [];
  const edges: GEdge[] = [];
  let prev: string | null = null;
  let maxToolRows = 0;

  shown.forEach((r, i) => {
    const children = kids.get(r.id) ?? [];
    const llm = children.filter((c) => c.kind === "llm_call");
    const x = PAD + i * (NODE_W + GAP_X);
    nodes.push({
      id: r.id, kind: r.kind === "tool_call" ? "tool" : r.kind === "step" ? "step" : "other",
      label: r.name, status: r.status, x, y: PAD, w: NODE_W, h: NODE_H,
      durationMs: r.duration_ms, tokensIn: llm.reduce((n, c) => n + (c.tokens_in ?? 0), 0),
      tokensOut: llm.reduce((n, c) => n + (c.tokens_out ?? 0), 0), llmCalls: llm.length,
      error: r.error, seq: r.seq,
    });
    if (prev) edges.push({ from: prev, to: r.id, kind: "handoff" });
    prev = r.id;
    const tools = children.filter((c) => c.kind === "tool_call");
    maxToolRows = Math.max(maxToolRows, tools.length);
    tools.forEach((t, j) => {
      nodes.push({
        id: t.id, kind: "tool", label: t.name, status: t.status,
        x, y: PAD + NODE_H + GAP_Y + j * (NODE_H - 8 + 14), w: NODE_W, h: NODE_H - 8,
        durationMs: t.duration_ms, tokensIn: 0, tokensOut: 0, llmCalls: 0, error: t.error, seq: t.seq,
      });
      edges.push({ from: r.id, to: t.id, kind: "tool" });
    });
  });

  const width = shown.length ? PAD * 2 + shown.length * NODE_W + (shown.length - 1) * GAP_X : PAD * 2;
  const height = PAD * 2 + NODE_H + (maxToolRows ? GAP_Y + maxToolRows * (NODE_H - 8) + (maxToolRows - 1) * 14 : 0);
  return { nodes, edges, width, height, hidden: Math.max(0, roots.length - shown.length) };
}
