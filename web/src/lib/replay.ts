import { useCallback, useEffect, useState } from "react";
import type { Span } from "../types";

/** The moments worth stepping through: each model call and each tool call, in order. */
export function replayEvents(spans: Span[]): Span[] {
  return spans.filter((s) => s.kind === "llm_call" || s.kind === "tool_call").sort((a, b) => a.seq - b.seq);
}

/** Highest span `seq` that has happened by `step` (-1 before the first event). */
export function thresholdSeq(events: Span[], step: number): number {
  if (step <= 0 || events.length === 0) return -1;
  return events[Math.min(step, events.length) - 1]!.seq;
}

/** The spans visible at `step`. At or past the last event this is the whole run, unchanged. */
export function visibleSpans(spans: Span[], events: Span[], step: number): Span[] {
  if (step >= events.length) return spans;
  const cut = thresholdSeq(events, step);
  return spans.filter((s) => s.seq <= cut);
}

export const clampStep = (step: number, max: number) => Math.max(0, Math.min(Math.trunc(step) || 0, Math.max(0, max)));

/**
 * Step/play state for a replay. `max` may grow (the Arena learns its longest lane as lanes load).
 * `resetKey` puts the replay back to `initial` when what is being replayed changes.
 */
export function useReplay(max: number, resetKey: unknown, initial = 0, intervalMs = 900) {
  const [step, setStepRaw] = useState(() => clampStep(initial, max));
  const [playing, setPlaying] = useState(false);
  useEffect(() => { setStepRaw(clampStep(initial, max)); setPlaying(false); }, [resetKey]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!playing) return;
    const t = setInterval(() => {
      setStepRaw((s) => {
        if (s >= max) { setPlaying(false); return max; }
        return s + 1;
      });
    }, intervalMs);
    return () => clearInterval(t);
  }, [playing, max, intervalMs]);
  const setStep = useCallback((n: number) => { setPlaying(false); setStepRaw(clampStep(n, max)); }, [max]);
  const toggle = useCallback(() => {
    if (!playing && step >= max) setStepRaw(0); // play from the end starts again
    setPlaying((p) => !p);
  }, [playing, step, max]);
  return { step: clampStep(step, max), setStep, playing, toggle };
}
