import { useState } from "react";
import { DEFAULT_WEIGHTS, KEYS, LABELS, isDefault, type Weights } from "../lib/reliability";
import { Card } from "./ui";

export function WeightPanel({ weights, onChange }: { weights: Weights; onChange: (w: Weights) => void }) {
  const [copied, setCopied] = useState(false);
  const total = KEYS.reduce((a, k) => a + weights[k], 0) || 1;
  async function copy() {
    try {
      await navigator.clipboard.writeText(window.location.href);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch { /* clipboard unavailable: the address bar already holds the link */ }
  }
  return (
    <Card className="mb-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="font-medium">What matters to you?</h2>
          <p className="text-sm text-mute">Reliability is a weighted mix. Move the sliders and the ranking updates. The link keeps your weights.</p>
        </div>
        <div className="flex gap-2">
          <button onClick={() => onChange({ ...DEFAULT_WEIGHTS })} disabled={isDefault(weights)} className="rounded-md border border-line px-3 py-1 text-sm disabled:opacity-40">Reset</button>
          <button onClick={copy} className="rounded-md bg-accent px-3 py-1 text-sm font-medium text-accent-fg">{copied ? "Link copied" : "Copy link"}</button>
        </div>
      </div>
      <div className="grid gap-x-8 gap-y-3 sm:grid-cols-2">
        {KEYS.map((k) => (
          <label key={k} className="block text-sm">
            <span className="flex justify-between"><span>{LABELS[k]}</span><span className="tabular-nums text-mute">{Math.round((weights[k] / total) * 100)}% of the score</span></span>
            <input
              type="range" min={0} max={100} step={5} value={weights[k]} className="w-full accent-[var(--accent)]"
              onChange={(e) => onChange({ ...weights, [k]: Number(e.target.value) })}
            />
          </label>
        ))}
      </div>
    </Card>
  );
}
