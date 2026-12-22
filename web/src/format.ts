export const pct = (x: number | null | undefined, d = 0) => (x == null ? "n/a" : `${(x * 100).toFixed(d)}%`);
export const num = (x: number | null | undefined, d = 2) => (x == null ? "n/a" : x.toFixed(d));
export const ms = (x: number | null | undefined) =>
  x == null ? "n/a" : x >= 1000 ? `${(x / 1000).toFixed(1)} s` : `${Math.round(x)} ms`;
export const pretty = (v: unknown) => (typeof v === "string" ? v : JSON.stringify(v, null, 2));
