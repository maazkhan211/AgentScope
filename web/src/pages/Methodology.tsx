import { useData } from "../data";
import type { FailuresFile, Manifest, TaskInfo } from "../types";
import { Card, Loading, PageTitle } from "../components/ui";

export default function Methodology() {
  const m = useData<Manifest>("manifest.json");
  const t = useData<TaskInfo[]>("tasks.json");
  const f = useData<FailuresFile>("failures.json");
  if (!m.data) return <Loading error={m.error} />;
  const b = m.data.benchmark;
  return (
    <>
      <PageTitle title="Methodology" sub={`Version ${m.data.methodology_version}. How the numbers are made, and what they cannot tell you.`} />
      <div className="space-y-4">
        <Card>
          <h2 className="font-medium">This benchmark</h2>
          <p className="mt-2 text-sm text-mute">
            {b.cases_per_task} cases per task, {b.repetitions} repetitions each at temperature {b.temperatures.join(", ")}, split “{b.split}”,
            seed {b.seed}{b.git_sha ? `, code version ${b.git_sha.slice(0, 7)}` : ""}. {b.complete ? "Complete." : "Still in progress."}
          </p>
        </Card>
        <Card>
          <h2 className="font-medium">Reliability Score</h2>
          <pre className="mt-2 overflow-x-auto font-mono text-sm">{`0.5 × quality + 0.2 × completion + 0.2 × consistency + 0.1 × (1 − failure severity)`}</pre>
          <p className="mt-2 text-sm text-mute">Weights are a judgement call. Intervals are 95% percentile bootstraps that resample cases, not runs, because repetitions of one case are not independent.</p>
          {f.data && (
            <p className="mt-2 text-sm text-mute">Severity: {Object.entries(f.data.severity).sort((a, b) => b[1] - a[1]).map(([k, v]) => `${k.replace(/_/g, " ")} ${v}`).join(" · ")}</p>
          )}
        </Card>
        <Card>
          <h2 className="font-medium">Tasks</h2>
          <ul className="mt-2 space-y-2 text-sm">
            {t.data?.map((x) => (
              <li key={x.id}><b>{x.title}</b> <span className="text-mute">({x.id}, {x.dataset.license ?? "unlicensed"}): {x.description}</span></li>
            ))}
          </ul>
        </Card>
        <Card className="border-warn/40">
          <h2 className="font-medium">Limitations</h2>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-mute">
            {m.data.limitations.map((l) => <li key={l}>{l}</li>)}
          </ul>
        </Card>
      </div>
    </>
  );
}
