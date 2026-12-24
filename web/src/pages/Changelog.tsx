import { useData } from "../data";
import type { ChangelogChange, ChangelogData, ChangelogEntry } from "../types";
import { Card, Loading, PageTitle } from "../components/ui";
import { pct } from "../format";

const LABEL: Record<ChangelogChange["status"], string> = {
  new: "New", removed: "Removed", regression: "Regression", improvement: "Improvement", within_noise: "Within noise", unchanged: "Unchanged",
};
const TONE: Record<ChangelogChange["status"], string> = {
  new: "text-info", removed: "text-mute", regression: "text-bad", improvement: "text-accent", within_noise: "text-mute", unchanged: "text-mute",
};

const ci = (c?: [number, number] | null) => (c ? `${pct(c[0])}–${pct(c[1])}` : "");
const day = (s?: string | null) => (s ? s.slice(0, 10) : "unknown date");

function Move({ c }: { c: ChangelogChange }) {
  if (c.rank_delta == null || c.rank_delta === 0) return <span className="text-mute">no move</span>;
  const up = c.rank_delta > 0;
  return (
    <span className={up ? "text-accent" : "text-bad"}>
      {up ? "▲" : "▼"} {Math.abs(c.rank_delta)} <span className="sr-only">{up ? "places up" : "places down"}</span>
    </span>
  );
}

function ChangeTable({ rows, showTask, baseline }: { rows: ChangelogChange[]; showTask?: boolean; baseline?: boolean }) {
  return (
    <Card className="overflow-x-auto p-0">
      <table className="w-full min-w-[720px] text-left text-sm">
        <thead className="border-b border-line text-mute"><tr>
          {["Agent", ...(showTask ? ["Task"] : []), "Status", ...(baseline ? ["Rank"] : ["Rank", "Move"]), "Quality (95% CI)"].map((h) => <th key={h} scope="col" className="px-4 py-3 font-medium">{h}</th>)}
        </tr></thead>
        <tbody>
          {rows.map((c) => (
            <tr key={`${c.agent}|${c.model}|${c.task ?? ""}`} className="border-b border-line last:border-0">
              <td className="px-4 py-3"><b>{c.agent}</b><div className="font-mono text-xs text-mute">{c.model}</div></td>
              {showTask && <td className="px-4 py-3 font-mono text-xs">{c.task}</td>}
              <td className={`px-4 py-3 ${TONE[c.status]}`}>{baseline ? (c.comparable === false ? "Partial coverage" : "Baseline") : LABEL[c.status]}</td>
              <td className="px-4 py-3">{c.rank_new ? `#${c.rank_new}` : c.comparable === false ? "not ranked" : "n/a"}{c.rank_old && c.rank_old !== c.rank_new ? <span className="text-mute"> (was #{c.rank_old})</span> : null}</td>
              {!baseline && <td className="px-4 py-3"><Move c={c} /></td>}
              <td className="px-4 py-3">
                {c.quality_old != null && c.quality_new != null ? (
                  <>
                    {pct(c.quality_old)} → <b>{pct(c.quality_new)}</b>
                    <div className="text-xs text-mute">{ci(c.quality_ci95_old)} → {ci(c.quality_ci95_new)}</div>
                  </>
                ) : (
                  <>
                    {pct(c.quality_new ?? c.quality_old)}
                    <div className="text-xs text-mute">{ci(c.quality_ci95_new)}</div>
                  </>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}

function Entry({ e }: { e: ChangelogEntry }) {
  const s = e.summary;
  const baseline = e.kind === "baseline";
  const notable = e.agents.filter((c) => c.status !== "unchanged");
  return (
    <section className="mb-10">
      <h2 className="text-xl font-medium">
        {baseline ? "Baseline" : "Changes"}: {e.to.benchmark} <span className="text-base font-normal text-mute">({day(e.to.as_of)})</span>
      </h2>
      <p className="mt-1 text-sm text-mute">
        {baseline
          ? "The first recorded standings. There is nothing earlier to compare against."
          : `Compared with ${e.from?.benchmark} (${day(e.from?.as_of)}).`}
      </p>
      {!baseline && (
        <ul className="my-4 flex flex-wrap gap-2 text-sm" aria-label="Summary">
          {[
            [s.regressions, "regressions"], [s.improvements, "improvements"], [s.within_noise, "within noise"],
            [s.rank_changes, "rank changes"], [s.agents_added, "added"], [s.agents_removed, "removed"],
          ].map(([n, label]) => (
            <li key={label as string} className="rounded-full border border-line bg-panel px-3 py-1"><b>{n}</b> {label}</li>
          ))}
        </ul>
      )}
      {e.caveats.map((c) => <p key={c} className="mb-3 rounded-lg border border-warn/40 bg-panel px-4 py-2 text-sm">{c}</p>)}
      <div className="mt-3">
        <ChangeTable rows={baseline ? e.agents : notable.length ? notable : e.agents} baseline={baseline} />
      </div>
      {e.tasks.length > 0 && (
        <>
          <h3 className="mb-2 mt-6 font-medium">By task</h3>
          <ChangeTable rows={e.tasks} showTask />
        </>
      )}
    </section>
  );
}

export default function Changelog() {
  const { data, error } = useData<ChangelogData>("changelog.json");
  if (error)
    return (
      <>
        <PageTitle title="Changelog" sub="What changed between benchmark runs." />
        <Card><p>No changelog recorded yet.</p>
          <p className="mt-2 text-sm text-mute">After exporting a benchmark, run <code className="font-mono">agentscope changelog</code>. To compare with the previous export, add <code className="font-mono">--old-rev HEAD</code> before committing the new data.</p></Card>
      </>
    );
  if (!data) return <Loading error={null} />;
  return (
    <>
      <PageTitle
        title="Changelog: what moved between runs"
        sub="Rank changes, regressions and new or removed agents between two exports. Benchmarks are run by hand on a local machine, so entries appear when the maker publishes a new run, not on a schedule."
      />
      <Card className="mb-8 border-warn/40">
        <h2 className="font-medium">How to read this</h2>
        <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-mute">
          <li>A change is called a regression or improvement only when the two 95% intervals do not overlap. Otherwise it is “within noise”.</li>
          <li>Ranks are by Reliability Score among agents that covered every task; partial-coverage agents are not ranked.</li>
          <li>If two runs used different settings, the entry says so and the comparison is only indicative.</li>
        </ul>
      </Card>
      {data.entries.map((e) => <Entry key={e.id} e={e} />)}
    </>
  );
}
