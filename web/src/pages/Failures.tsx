import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useData } from "../data";
import type { FailureCluster, FailureExplorerData, FailureRecord } from "../types";
import { Card, Loading, PageTitle } from "../components/ui";
import { pct } from "../format";

const label = (s: string) => s.replace(/_/g, " ");
const PAGE = 20;
const DATASET_URL = "https://github.com/maazkhan211/AgentScope/blob/main/dataset/failures.jsonl";

type Filters = { category: string; subtype: string; task: string; agent: string; model: string; benchmark: string };
const NONE: Filters = { category: "", subtype: "", task: "", agent: "", model: "", benchmark: "" };

export default function Failures() {
  const { data, error } = useData<FailureExplorerData>("failure_explorer.json");
  const [f, setF] = useState<Filters>(NONE);
  const [sort, setSort] = useState<"severity" | "agent">("severity");
  const [shown, setShown] = useState(PAGE);
  const set = (patch: Partial<Filters>) => { setF((p) => ({ ...p, ...patch })); setShown(PAGE); };

  const rows = useMemo(() => {
    if (!data) return [];
    const r = data.records.filter((x) =>
      (!f.category || x.category === f.category) && (!f.subtype || x.subtype === f.subtype) &&
      (!f.task || x.task_id === f.task) && (!f.agent || x.agent === f.agent) &&
      (!f.model || x.model === f.model) && (!f.benchmark || x.benchmark === f.benchmark));
    return [...r].sort((a, b) =>
      sort === "severity"
        ? b.severity - a.severity || a.failure_id.localeCompare(b.failure_id)
        : a.agent.localeCompare(b.agent) || a.failure_id.localeCompare(b.failure_id));
  }, [data, f, sort]);

  if (!data) return <Loading error={error} />;
  const opts = (k: keyof FailureRecord) => [...new Set(data.records.map((x) => String(x[k])))].sort();
  const cats = Object.entries(data.summary.by_category).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  const max = Math.max(...cats.map(([, n]) => n));
  const active = Object.values(f).some(Boolean);
  const clusters = data.summary.clusters.filter((c) => !f.category || c.category === f.category).slice(0, 8);

  return (
    <>
      <PageTitle
        title="Failure Explorer"
        sub={`${data.summary.total} labelled failures from every benchmark on this site: what the agent was asked, what it said, what was expected, and why it counts as a failure. The same records are published as an open dataset.`}
      />
      <p className="-mt-4 mb-6 text-sm">
        <a className="text-accent underline" href={DATASET_URL}>Download failures.jsonl</a>
        <span className="text-mute"> · CC BY 4.0 · see the dataset card for biases and limits</span>
      </p>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <h2 className="font-medium">By category</h2>
          <p className="mb-3 text-sm text-mute">Select a bar to filter. Labels come from a deterministic classifier, not a judge model.</p>
          <ul className="space-y-1.5">
            {cats.map(([c, n]) => (
              <li key={c}>
                <button className={`flex w-full items-center gap-3 rounded px-1 py-0.5 text-left text-sm hover:bg-line/40 ${f.category === c ? "bg-line/60" : ""}`}
                  aria-pressed={f.category === c} onClick={() => set({ category: f.category === c ? "" : c, subtype: "" })}>
                  <span className="w-36 shrink-0">{label(c)}</span>
                  <span className="h-3 flex-1 rounded bg-line/50"><span className="block h-3 rounded bg-accent" style={{ width: `${(n / max) * 100}%` }} /></span>
                  <span className="w-20 text-right tabular-nums">{n} <span className="text-mute">({pct(n / data.summary.total)})</span></span>
                </button>
              </li>
            ))}
          </ul>
        </Card>

        <Card>
          <h2 className="font-medium">Common patterns</h2>
          <p className="mb-3 text-sm text-mute">Failures grouped by category and a finer subtype. Select one to read its examples.</p>
          <ul className="space-y-2">
            {clusters.map((c) => <ClusterRow key={c.category + c.subtype} c={c} on={f.subtype === c.subtype && f.category === c.category}
              pick={() => set(f.subtype === c.subtype && f.category === c.category ? { subtype: "", category: "" } : { category: c.category, subtype: c.subtype })} />)}
          </ul>
        </Card>
      </div>

      <section className="mt-8" aria-labelledby="records">
        <div className="mb-3 flex flex-wrap items-end gap-3">
          <h2 id="records" className="mr-auto text-xl font-medium">{rows.length} failure{rows.length === 1 ? "" : "s"}{active ? " match" : ""}</h2>
          <Select name="Task" value={f.task} options={opts("task_id")} onChange={(v) => set({ task: v })} />
          <Select name="Agent" value={f.agent} options={opts("agent")} onChange={(v) => set({ agent: v })} />
          <Select name="Model" value={f.model} options={opts("model")} onChange={(v) => set({ model: v })} />
          <Select name="Benchmark" value={f.benchmark} options={opts("benchmark")} onChange={(v) => set({ benchmark: v })} />
          <label className="text-sm"><span className="mb-1 block text-mute">Sort</span>
            <select className="rounded border border-line bg-panel px-2 py-1.5" value={sort} onChange={(e) => setSort(e.target.value as "severity" | "agent")}>
              <option value="severity">Most severe first</option><option value="agent">By agent</option>
            </select></label>
          {active && <button className="rounded border border-line px-3 py-1.5 text-sm hover:border-accent" onClick={() => { setF(NONE); setShown(PAGE); }}>Clear filters</button>}
        </div>
        <ul className="space-y-3">
          {rows.slice(0, shown).map((r) => <Record key={r.failure_id} r={r} />)}
        </ul>
        {rows.length === 0 && <Card><p className="text-mute">No failures match these filters.</p></Card>}
        {shown < rows.length && (
          <button className="mt-4 rounded border border-line px-4 py-2 text-sm hover:border-accent" onClick={() => setShown(shown + PAGE)}>
            Show {Math.min(PAGE, rows.length - shown)} more ({rows.length - shown} left)
          </button>
        )}
      </section>

      <Card className="mt-8 border-warn/40">
        <h2 className="font-medium">Read with care</h2>
        <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-mute">
          <li>These are failures of small local models on synthetic tasks. They say little about larger models or real workloads.</li>
          <li>Counts reflect what was run, not how often an agent fails in general. The Break Lab runs add many failures on purpose.</li>
          <li>A correct answer with wrong citations is filed under “other” (subtype “wrong or missing citations”).</li>
        </ul>
      </Card>
    </>
  );
}

function Select({ name, value, options, onChange }: { name: string; value: string; options: string[]; onChange: (v: string) => void }) {
  return (
    <label className="text-sm"><span className="mb-1 block text-mute">{name}</span>
      <select className="max-w-[11rem] rounded border border-line bg-panel px-2 py-1.5" value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">All</option>{options.map((o) => <option key={o} value={o}>{o}</option>)}
      </select></label>
  );
}

function ClusterRow({ c, on, pick }: { c: FailureCluster; on: boolean; pick: () => void }) {
  const top = Object.entries(c.agents).slice(0, 3).map(([a, n]) => `${a} ${n}`).join(", ");
  return (
    <li>
      <button className={`w-full rounded border px-3 py-2 text-left text-sm hover:border-accent ${on ? "border-accent" : "border-line"}`} aria-pressed={on} onClick={pick}>
        <span className="flex justify-between gap-3"><b>{label(c.subtype)}</b><span className="tabular-nums">{c.count} · {pct(c.share)}</span></span>
        <span className="block text-xs text-mute">{label(c.category)} · {top}</span>
      </button>
    </li>
  );
}

function Record({ r }: { r: FailureRecord }) {
  const [open, setOpen] = useState(false);
  const pert = r.perturbation_kind === "none" ? null : `${label(r.perturbation_kind)} level ${r.perturbation_severity}`;
  return (
    <li>
      <Card>
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <span className="rounded border border-bad/50 px-2 py-0.5 text-xs text-bad">{label(r.category)}</span>
          <b>{label(r.subtype)}</b>
          <span className="text-mute">· {r.agent} · {r.model} · {r.task_id}{pert ? ` · ${pert}` : ""}</span>
        </div>
        {r.detail && <p className="mt-2 text-sm">{r.detail}</p>}
        <div className="mt-2 flex gap-4 text-sm">
          <button className="text-mute underline" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? "Hide" : "Show"} input and output</button>
          {r.trace && <Link className="text-accent underline" to={`/run/${r.run_id}${r.trace === "portfolio/runs" ? "?src=portfolio" : ""}`}>Open run trace</Link>}
        </div>
        {open && (
          <dl className="mt-3 space-y-3 text-sm">
            {([["Input", r.input], ["Expected", r.expected], ["Agent output", r.output]] as const).map(([k, v]) => (
              <div key={k}><dt className="text-mute">{k}</dt><dd><pre className="mt-1 max-h-60 overflow-auto whitespace-pre-wrap rounded bg-ink p-3 font-mono text-xs">{v || "(empty)"}</pre></dd></div>
            ))}
          </dl>
        )}
      </Card>
    </li>
  );
}
