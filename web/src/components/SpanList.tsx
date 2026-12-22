import type { Span } from "../types";
import { ms, pretty } from "../format";

const KIND: Record<string, string> = {
  llm_call: "text-sky-300", tool_call: "text-accent", step: "text-mute", retrieval: "text-violet-300", evaluation: "text-warn",
};

/** Renders spans as text only (React escapes everything), so model output can never inject markup. */
export function SpanList({ spans }: { spans: Span[] }) {
  const depth = new Map<string, number>();
  for (const s of spans) depth.set(s.id, s.parent && depth.has(s.parent) ? depth.get(s.parent)! + 1 : 0);
  return (
    <ol className="space-y-2">
      {spans.map((s) => (
        <li key={s.id} style={{ marginLeft: Math.min(depth.get(s.id) ?? 0, 4) * 16 }}>
          <details className="rounded-lg border border-line bg-panel px-4 py-2">
            <summary className="cursor-pointer text-sm">
              <span className={`mr-2 font-mono text-xs ${KIND[s.kind] ?? ""}`}>{s.kind}</span>
              {s.name}
              <span className="ml-2 text-xs text-mute">{ms(s.duration_ms)}{s.tokens_in != null ? ` · ${s.tokens_in}→${s.tokens_out ?? 0} tok` : ""}</span>
              {s.status !== "ok" && <span className="ml-2 text-xs text-bad">{s.status}</span>}
            </summary>
            {s.input != null && <><div className="mt-2 text-xs text-mute">Input</div><pre className="max-h-64 overflow-auto whitespace-pre-wrap break-words font-mono text-xs">{pretty(s.input)}</pre></>}
            {s.output != null && <><div className="mt-2 text-xs text-mute">Output</div><pre className="max-h-64 overflow-auto whitespace-pre-wrap break-words font-mono text-xs">{pretty(s.output)}</pre></>}
            {s.error && <p className="mt-2 text-xs text-bad">{s.error}</p>}
          </details>
        </li>
      ))}
    </ol>
  );
}
