import { describe, expect, it } from "vitest";
import { DEFAULT_WEIGHTS, formatWeights, parseWeights, reliability } from "./reliability";
import { paretoFrontier } from "./pareto";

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
