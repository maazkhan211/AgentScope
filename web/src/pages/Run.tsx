import { useMemo } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { useData } from "../data";
import type { RunDetail } from "../types";
import { Card, Loading, PageTitle, StatusPill } from "../components/ui";
import { ms, num } from "../format";
import { SpanList } from "../components/SpanList";
import { WorkflowGraph } from "../components/WorkflowGraph";
import { replayEvents, thresholdSeq, useReplay, visibleSpans } from "../lib/replay";

export default function RunPage() {
  const { id = "" } = useParams();
  const [params] = useSearchParams();
  const dir = params.get("src") === "portfolio" ? "portfolio/runs" : "runs";
  const ok = /^[0-9a-f]{32}$/.test(id);
  const { data: r, error } = useData<RunDetail>(ok ? `${dir}/${id}.json` : null);
  if (!ok) return <p className="text-bad">That is not a valid run id.</p>;
  if (!r) return <Loading error={error} />;
  return <RunView r={r} dir={dir} />;
}

function RunView({ r, dir }: { r: RunDetail; dir: string }) {
  const events = useMemo(() => replayEvents(r.spans), [r.spans]);
  // Opens on the full trace; the slider takes you back through it.
  const rp = useReplay(events.length, r.id, events.length);
  const atEnd = rp.step >= events.length;
  const shownSpans = useMemo(() => visibleSpans(r.spans, events, rp.step), [r.spans, events, rp.step]);
  const current = rp.step > 0 ? events[rp.step - 1] : undefined;
  return (
    <>
      <PageTitle title="Run inspector" sub={`${r.agent} on ${r.model} · ${r.task} · repetition ${r.repetition + 1}`} />
      <div className="mb-6 grid gap-4 sm:grid-cols-4">
        <Card><StatusPill status={r.status} /><div className="mt-2 text-sm text-mute">Status</div></Card>
        <Card><div className="text-2xl tabular-nums">{num(r.scores.primary)}</div><div className="text-sm text-mute">Primary score</div></Card>
        <Card><div className="text-2xl tabular-nums">{ms(r.latency_ms)}</div><div className="text-sm text-mute">Latency</div></Card>
        <Card><div className="text-2xl tabular-nums">{r.input_tokens + r.output_tokens}</div><div className="text-sm text-mute">Tokens (cost ${r.cost_usd.toFixed(2)})</div></Card>
      </div>
      {events.length > 0 && (
        <Card className="mb-6">
          <div className="flex flex-wrap items-center gap-4">
            <button className="rounded-md bg-accent px-3 py-1 text-sm font-medium text-accent-fg" onClick={rp.toggle}>
              {rp.playing ? "Pause" : atEnd ? "Replay" : "Play"}
            </button>
            <label className="flex flex-1 items-center gap-3 text-sm text-mute">Replay
              <input
                type="range" min={0} max={events.length} value={rp.step} className="min-w-40 flex-1"
                onChange={(e) => rp.setStep(Number(e.target.value))}
                aria-label="Replay step"
                aria-valuetext={current ? `Step ${rp.step} of ${events.length}: ${current.kind === "tool_call" ? "tool call" : "model call"} ${current.name}` : `Before the first step, 0 of ${events.length}`}
              />
              <span className="w-12 tabular-nums">{rp.step}/{events.length}</span>
            </label>
          </div>
          <p className="mt-2 text-sm text-mute" aria-live="polite">
            {atEnd
              ? "Showing the whole run. Drag back, or press Replay, to watch it unfold."
              : current
                ? <>Step {rp.step} of {events.length}: <b className="text-fg">{current.kind === "tool_call" ? "tool call" : "model call"} · {current.name}</b>{current.status !== "ok" && <span className="text-bad"> ({current.status})</span>}. The rest has not happened yet.</>
                : "Before the first step. Nothing has happened yet."}
          </p>
        </Card>
      )}
      {atEnd && r.failures.length > 0 && (
        <Card className="mb-6 border-warn/40">
          <h2 className="font-medium">Failure</h2>
          {r.failures.map((f, i) => <p key={i} className="mt-1 text-sm"><b>{f.category.replace(/_/g, " ")}</b>{f.detail ? `: ${f.detail}` : ""}</p>)}
        </Card>
      )}
      {atEnd && (
        <Card className="mb-6">
          <h2 className="mb-2 font-medium">Final output</h2>
          <pre className="whitespace-pre-wrap break-words font-mono text-sm text-mute">{r.final_output ?? "(none)"}</pre>
        </Card>
      )}
      <h2 className="mb-3 font-medium">Workflow</h2>
      <div className="mb-6"><WorkflowGraph spans={r.spans} upToSeq={atEnd ? undefined : thresholdSeq(events, rp.step)} /></div>
      <h2 className="mb-3 font-medium">Trace</h2>
      <SpanList spans={shownSpans} />
      {dir === "runs" && <p className="mt-6 text-sm"><Link className="text-accent underline" to={`/arena?case=${r.case}`}>Compare this case across agents</Link></p>}
    </>
  );
}
