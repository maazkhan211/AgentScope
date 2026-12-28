import { Link, useParams, useSearchParams } from "react-router-dom";
import { useData } from "../data";
import type { RunDetail } from "../types";
import { Card, Loading, PageTitle, StatusPill } from "../components/ui";
import { ms, num } from "../format";
import { SpanList } from "../components/SpanList";
import { WorkflowGraph } from "../components/WorkflowGraph";

export default function RunPage() {
  const { id = "" } = useParams();
  const [params] = useSearchParams();
  const dir = params.get("src") === "portfolio" ? "portfolio/runs" : "runs";
  const ok = /^[0-9a-f]{32}$/.test(id);
  const { data: r, error } = useData<RunDetail>(ok ? `${dir}/${id}.json` : null);
  if (!ok) return <p className="text-bad">That is not a valid run id.</p>;
  if (!r) return <Loading error={error} />;
  return (
    <>
      <PageTitle title="Run inspector" sub={`${r.agent} on ${r.model} · ${r.task} · repetition ${r.repetition + 1}`} />
      <div className="mb-6 grid gap-4 sm:grid-cols-4">
        <Card><StatusPill status={r.status} /><div className="mt-2 text-sm text-mute">Status</div></Card>
        <Card><div className="text-2xl tabular-nums">{num(r.scores.primary)}</div><div className="text-sm text-mute">Primary score</div></Card>
        <Card><div className="text-2xl tabular-nums">{ms(r.latency_ms)}</div><div className="text-sm text-mute">Latency</div></Card>
        <Card><div className="text-2xl tabular-nums">{r.input_tokens + r.output_tokens}</div><div className="text-sm text-mute">Tokens (cost ${r.cost_usd.toFixed(2)})</div></Card>
      </div>
      {r.failures.length > 0 && (
        <Card className="mb-6 border-warn/40">
          <h2 className="font-medium">Failure</h2>
          {r.failures.map((f, i) => <p key={i} className="mt-1 text-sm"><b>{f.category.replace(/_/g, " ")}</b>{f.detail ? `: ${f.detail}` : ""}</p>)}
        </Card>
      )}
      <Card className="mb-6">
        <h2 className="mb-2 font-medium">Final output</h2>
        <pre className="whitespace-pre-wrap break-words font-mono text-sm text-mute">{r.final_output ?? "(none)"}</pre>
      </Card>
      <h2 className="mb-3 font-medium">Workflow</h2>
      <div className="mb-6"><WorkflowGraph spans={r.spans} /></div>
      <h2 className="mb-3 font-medium">Trace</h2>
      <SpanList spans={r.spans} />
      {dir === "runs" && <p className="mt-6 text-sm"><Link className="text-accent underline" to={`/arena?case=${r.case}`}>Compare this case across agents</Link></p>}
    </>
  );
}
