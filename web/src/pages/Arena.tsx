import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useData } from "../data";
import type { CaseDetail, RunDetail, RunIndexRow } from "../types";
import { Card, Loading, PageTitle, StatusPill } from "../components/ui";
import { ms, num, pretty } from "../format";

export default function Arena() {
  const idx = useData<RunIndexRow[]>("runs/index.json");
  const [params, setParams] = useSearchParams();
  const cases = useMemo(() => {
    const m = new Map<number, string>();
    idx.data?.forEach((r) => m.set(r.case, r.task));
    return [...m.entries()].sort((a, b) => a[1].localeCompare(b[1]) || a[0] - b[0]);
  }, [idx.data]);
  const caseId = Number(params.get("case") ?? cases[0]?.[0] ?? 0);
  const rows = useMemo(
    () => (idx.data ?? []).filter((r) => r.case === caseId && r.repetition === 0),
    [idx.data, caseId],
  );
  const [model, setModel] = useState("");
  const models = [...new Set(rows.map((r) => r.model))];
  const shown = rows.filter((r) => r.model === (model || models[0]));
  const caseData = useData<CaseDetail>(caseId ? `cases/${caseId}.json` : null);

  const [step, setStep] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [maxSteps, setMaxSteps] = useState(1);
  const grow = useCallback((n: number) => setMaxSteps((m) => Math.max(m, n)), []);
  useEffect(() => { setStep(0); setPlaying(false); }, [caseId, model]);
  useEffect(() => {
    if (!playing) return;
    const t = setInterval(() => setStep((s) => { if (s >= maxSteps) { setPlaying(false); return s; } return s + 1; }), 900);
    return () => clearInterval(t);
  }, [playing, maxSteps]);

  if (!idx.data) return <Loading error={idx.error} />;
  return (
    <>
      <PageTitle title="Arena" sub="The same case, run through every agent. Replay the traces step by step and watch where they diverge." />
      <div className="mb-4 flex flex-wrap items-center gap-4">
        <label className="text-sm text-mute">Case{" "}
          <select className="ml-1 rounded-md border border-line bg-panel px-2 py-1 text-white" value={caseId} onChange={(e) => setParams({ case: e.target.value })}>
            {cases.map(([id, t]) => <option key={id} value={id}>{t} · #{id}</option>)}
          </select>
        </label>
        {models.length > 1 && (
          <label className="text-sm text-mute">Model{" "}
            <select className="ml-1 rounded-md border border-line bg-panel px-2 py-1 text-white" value={model || models[0]} onChange={(e) => setModel(e.target.value)}>
              {models.map((m) => <option key={m}>{m}</option>)}
            </select>
          </label>
        )}
        <button className="rounded-md bg-accent px-3 py-1 text-sm font-medium text-black" onClick={() => { if (step >= maxSteps) setStep(0); setPlaying((p) => !p); }}>
          {playing ? "Pause" : "Play"}
        </button>
        <label className="flex items-center gap-2 text-sm text-mute">Step
          <input type="range" min={0} max={maxSteps} value={step} onChange={(e) => { setPlaying(false); setStep(Number(e.target.value)); }} aria-label="Replay step" />
          <span className="w-10 tabular-nums">{step}/{maxSteps}</span>
        </label>
      </div>
      {caseData.data && (
        <Card className="mb-4">
          <div className="text-xs text-mute">Task input</div>
          <pre className="max-h-40 overflow-auto whitespace-pre-wrap break-words font-mono text-xs">{pretty(caseData.data.input)}</pre>
          <div className="mt-2 text-xs text-mute">Expected</div>
          <pre className="max-h-24 overflow-auto whitespace-pre-wrap break-words font-mono text-xs text-accent">{pretty(caseData.data.expected)}</pre>
        </Card>
      )}
      <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-4">
        {shown.map((r) => <Lane key={r.id} row={r} step={step} onSteps={grow} />)}
      </div>
    </>
  );
}

function Lane({ row, step, onSteps }: { row: RunIndexRow; step: number; onSteps: (n: number) => void }) {
  const { data: run, error } = useData<RunDetail>(`runs/${row.id}.json`);
  const events = useMemo(() => run?.spans.filter((s) => s.kind === "llm_call" || s.kind === "tool_call") ?? [], [run]);
  useEffect(() => { onSteps(events.length + 1); }, [events.length, onSteps]);
  if (!run) return <Card><Loading error={error} /></Card>;
  const done = step > events.length;
  return (
    <Card className="flex flex-col gap-2">
      <div className="flex items-center justify-between">
        <h2 className="font-medium">{run.agent}</h2>
        {done ? <StatusPill status={run.status} /> : <span className="text-xs text-mute">running…</span>}
      </div>
      <ol className="space-y-1.5 text-xs">
        {events.slice(0, step).map((s) => (
          <li key={s.id} className="rounded border border-line px-2 py-1">
            <span className={s.kind === "tool_call" ? "text-accent" : "text-sky-300"}>{s.kind === "tool_call" ? "tool" : "model"}</span>{" "}
            <span className="text-mute">{s.name} · {ms(s.duration_ms)}</span>
            <div className="mt-1 line-clamp-3 break-words font-mono text-mute">{pretty(s.output).slice(0, 220)}</div>
          </li>
        ))}
      </ol>
      {done && (
        <div className="mt-auto border-t border-line pt-2 text-sm">
          <div className="line-clamp-4 break-words font-mono text-xs">{run.final_output ?? "(no answer)"}</div>
          <div className="mt-1 flex items-center justify-between text-xs text-mute">
            <span>score <b className="text-white">{num(run.scores.primary)}</b></span>
            <Link className="text-accent underline" to={`/run/${run.id}`}>inspect</Link>
          </div>
        </div>
      )}
    </Card>
  );
}
