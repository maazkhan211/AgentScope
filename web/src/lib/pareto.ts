export interface Point {
  id: string;
  x: number; // cost-like: lower is better
  y: number; // quality-like: higher is better
}

/** Ids of points no other point beats on both axes (ties count as not beaten). */
export function paretoFrontier(points: Point[]): Set<string> {
  const out = new Set<string>();
  for (const p of points) {
    const dominated = points.some(
      (q) => q.id !== p.id && q.x <= p.x && q.y >= p.y && (q.x < p.x || q.y > p.y),
    );
    if (!dominated) out.add(p.id);
  }
  return out;
}
