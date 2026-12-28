import { describe, expect, it } from "vitest";
import { DEFAULT_WEIGHTS, formatWeights, parseWeights, reliability } from "./reliability";
import { paretoFrontier } from "./pareto";
import { buildGraph, MAX_STEPS } from "./graph";
import { clampStep, replayEvents, thresholdSeq, visibleSpans } from "./replay";
import type { Span } from "../types";

const row = { quality: 0.8, completion_rate: 0.5, consistency: 0.6, failure_severity: 0.4 };

describe("reliability", () => {
  it("matches the Python formula for the default weights", () => {
    expect(reliability(row, DEFAULT_WEIGHTS)).toBeCloseTo(0.5 * 0.8 + 0.2 * 0.5 + 0.2 * 0.6 + 0.1 * 0.6, 10);
  });
  it("normalises weights, so scale does not matter", () => {
    expect(reliability(row, { quality: 5, completion: 2, consistency: 2, severity: 1 })).toBeCloseTo(
      reliability(row, DEFAULT_WEIGHTS)!,
      10,
    );
  });
  it("can rank by a single component", () => {
    expect(reliability(row, { quality: 0, completion: 0, consistency: 1, severity: 0 })).toBeCloseTo(0.6, 10);
  });
  it("is null when data or weights are missing", () => {
    expect(reliability({ ...row, consistency: null }, DEFAULT_WEIGHTS)).toBeNull();
    expect(reliability(row, { quality: 0, completion: 0, consistency: 0, severity: 0 })).toBeNull();
  });
});

describe("weights in the URL", () => {
  it("round-trips", () => {
    const w = { quality: 70, completion: 10, consistency: 10, severity: 10 };
    expect(parseWeights(formatWeights(w))).toEqual(w);
  });
  it.each([null, "", "1,2,3", "a,b,c,d", "-1,5,5,5", "0,0,0,0", "500,1,1,1", "1,2,3,4,5"])(
    "falls back to defaults for %j",
    (s) => expect(parseWeights(s)).toEqual(DEFAULT_WEIGHTS),
  );
});

describe("paretoFrontier", () => {
  it("keeps only non-dominated points", () => {
    const f = paretoFrontier([
      { id: "fast-bad", x: 1, y: 0.2 },
      { id: "slow-good", x: 5, y: 0.9 },
      { id: "dominated", x: 6, y: 0.5 },
      { id: "mid", x: 3, y: 0.6 },
    ]);
    expect([...f].sort()).toEqual(["fast-bad", "mid", "slow-good"]);
  });
  it("does not drop exact ties", () => {
    expect(paretoFrontier([{ id: "a", x: 1, y: 1 }, { id: "b", x: 1, y: 1 }]).size).toBe(2);
  });
  it("handles empty input", () => expect(paretoFrontier([]).size).toBe(0));
});

describe("parity with the exported data", () => {
  it("recomputing with default weights reproduces every exported reliability score", async () => {
    const { readFileSync } = await import("node:fs");
    const lb = JSON.parse(readFileSync("public/data/leaderboard.json", "utf-8"));
    const rows = [...lb.overall, ...lb.by_task];
    expect(rows.length).toBeGreaterThan(0);
    for (const r of rows) {
      const got = reliability(r, DEFAULT_WEIGHTS);
      if (r.reliability == null) expect(got).toBeNull();
      else expect(got).toBeCloseTo(r.reliability, 4);
    }
  });
});

import { diffWords } from "./diff";

describe("diffWords", () => {
  it("marks only changed words", () => {
    const segs = diffWords("the quick fox", "the quikc fox");
    expect(segs.filter((s) => s.changed).map((s) => s.text)).toEqual(["quikc"]);
    expect(segs.map((s) => s.text).join("")).toBe("the quikc fox");
  });
  it("marks nothing when identical, everything when added", () => {
    expect(diffWords("a b", "a b").some((s) => s.changed)).toBe(false);
    expect(diffWords("", "new text").every((s) => s.changed)).toBe(true);
  });
  it("always reproduces the new text exactly", () => {
    const after = "Note:  extra   words\nhere";
    expect(diffWords("Note: extra words", after).map((s) => s.text).join("")).toBe(after);
  });
});


const sp = (seq: number, id: string, parent: string | null, kind: string, name: string, extra: Partial<Span> = {}): Span => ({
  seq, id, parent, kind, name, input: null, output: null, duration_ms: 10, tokens_in: null, tokens_out: null, status: "ok", error: null, ...extra,
});

describe("buildGraph", () => {
  it("is empty for no spans", () => {
    const g = buildGraph([]);
    expect(g.nodes).toEqual([]);
    expect(g.edges).toEqual([]);
    expect(g.hidden).toBe(0);
  });

  it("draws one node per step with handoff edges, folding LLM calls into metrics", () => {
    const g = buildGraph([
      sp(0, "s1", null, "step", "plan"),
      sp(1, "l1", "s1", "llm_call", "plan", { tokens_in: 100, tokens_out: 20 }),
      sp(2, "s2", null, "step", "answer"),
      sp(3, "l2", "s2", "llm_call", "answer", { tokens_in: 50, tokens_out: 5 }),
    ]);
    expect(g.nodes.map((n) => n.id)).toEqual(["s1", "s2"]);
    expect(g.edges).toEqual([{ from: "s1", to: "s2", kind: "handoff" }]);
    expect(g.nodes[0]).toMatchObject({ tokensIn: 100, tokensOut: 20, llmCalls: 1 });
  });

  it("hangs tool calls under their step and keeps their status", () => {
    const g = buildGraph([
      sp(0, "s1", null, "step", "react_1"),
      sp(1, "t1", "s1", "tool_call", "calculator", { status: "error", error: "bad expression" }),
      sp(2, "t2", "s1", "tool_call", "search"),
    ]);
    const tools = g.nodes.filter((n) => n.kind === "tool");
    expect(tools.map((t) => t.label)).toEqual(["calculator", "search"]);
    expect(tools[0]).toMatchObject({ status: "error", error: "bad expression" });
    expect(tools[1]!.y).toBeGreaterThan(tools[0]!.y);
    expect(g.edges.filter((e) => e.kind === "tool").map((e) => e.from)).toEqual(["s1", "s1"]);
    expect(g.height).toBeGreaterThan(buildGraph([sp(0, "s1", null, "step", "x")]).height);
  });

  it("treats a span with a missing or self parent as top level instead of dropping it", () => {
    const g = buildGraph([sp(0, "a", "ghost", "step", "orphan"), sp(1, "b", "b", "step", "selfish")]);
    expect(g.nodes.map((n) => n.id)).toEqual(["a", "b"]);
  });

  it("orders by seq even if the input is shuffled", () => {
    const g = buildGraph([sp(2, "b", null, "step", "second"), sp(0, "a", null, "step", "first")]);
    expect(g.nodes.map((n) => n.label)).toEqual(["first", "second"]);
  });

  it("caps the number of steps and reports how many were hidden", () => {
    const spans = Array.from({ length: MAX_STEPS + 5 }, (_, i) => sp(i, `s${i}`, null, "step", `react_${i + 1}`));
    const g = buildGraph(spans);
    expect(g.nodes).toHaveLength(MAX_STEPS);
    expect(g.hidden).toBe(5);
  });

  it("has no overlapping nodes", () => {
    const g = buildGraph([
      sp(0, "s1", null, "step", "a"), sp(1, "t1", "s1", "tool_call", "x"), sp(2, "t2", "s1", "tool_call", "y"),
      sp(3, "s2", null, "step", "b"), sp(4, "t3", "s2", "tool_call", "z"),
    ]);
    for (const a of g.nodes) for (const b of g.nodes) {
      if (a.id >= b.id) continue;
      const apart = a.x + a.w <= b.x || b.x + b.w <= a.x || a.y + a.h <= b.y || b.y + b.h <= a.y;
      expect(apart).toBe(true);
    }
  });
});

describe("replay helpers", () => {
  const spans: Span[] = [
    sp(0, "s1", null, "step", "react_1"),
    sp(1, "l1", "s1", "llm_call", "reason"),
    sp(2, "t1", "s1", "tool_call", "calculator"),
    sp(3, "s2", null, "step", "react_2"),
    sp(4, "l2", "s2", "llm_call", "reason"),
  ];
  const events = replayEvents(spans);

  it("lists only model and tool calls, in order", () => {
    expect(events.map((e) => e.id)).toEqual(["l1", "t1", "l2"]);
    expect(replayEvents([sp(1, "b", null, "llm_call", "x"), sp(0, "a", null, "tool_call", "y")]).map((e) => e.id)).toEqual(["a", "b"]);
  });

  it("finds how far the run has got at each step", () => {
    expect([0, 1, 2, 3, 99].map((k) => thresholdSeq(events, k))).toEqual([-1, 1, 2, 4, 4]);
    expect(thresholdSeq([], 3)).toBe(-1);
  });

  it("shows nothing at step 0, a growing prefix in between, and the whole run at the end", () => {
    expect(visibleSpans(spans, events, 0)).toEqual([]);
    expect(visibleSpans(spans, events, 1).map((s) => s.id)).toEqual(["s1", "l1"]);
    expect(visibleSpans(spans, events, 2).map((s) => s.id)).toEqual(["s1", "l1", "t1"]);
    expect(visibleSpans(spans, events, 3)).toBe(spans);
    expect(visibleSpans(spans, events, 9)).toBe(spans);
  });

  it("keeps a run with no events fully visible", () => {
    const only = [sp(0, "s1", null, "step", "answer")];
    expect(visibleSpans(only, replayEvents(only), 0)).toBe(only);
  });

  it("clamps the step to a valid range and survives bad input", () => {
    expect(clampStep(-3, 5)).toBe(0);
    expect(clampStep(9, 5)).toBe(5);
    expect(clampStep(2.9, 5)).toBe(2);
    expect(clampStep(Number.NaN, 5)).toBe(0);
    expect(clampStep(3, -1)).toBe(0);
  });
});
