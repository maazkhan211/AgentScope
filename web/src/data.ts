import { useEffect, useState } from "react";

const BASE = `${import.meta.env.BASE_URL}data/`;
const cache = new Map<string, Promise<unknown>>();

export function load<T>(path: string): Promise<T> {
  let p = cache.get(path);
  if (!p) {
    p = fetch(BASE + path).then((r) => {
      if (!r.ok) throw new Error(`Could not load ${path} (HTTP ${r.status})`);
      return r.json();
    });
    p.catch(() => cache.delete(path)); // allow a retry after a failure
    cache.set(path, p);
  }
  return p as Promise<T>;
}

export type State<T> = { data: T | null; error: string | null };

export function useData<T>(path: string | null): State<T> {
  const [state, set] = useState<State<T>>({ data: null, error: null });
  useEffect(() => {
    if (path === null) return;
    let live = true;
    set({ data: null, error: null });
    load<T>(path).then(
      (data) => live && set({ data, error: null }),
      (e: Error) => live && set({ data: null, error: e.message }),
    );
    return () => { live = false; };
  }, [path]);
  return state;
}
