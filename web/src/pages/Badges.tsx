import { useState } from "react";
import { useData } from "../data";
import type { BadgeIndex } from "../types";
import { Card, Loading, PageTitle } from "../components/ui";
import { pct } from "../format";

const SITE = "https://agentscope.maazrehman368.workers.dev";
const REPO = "https://github.com/maazkhan211/AgentScope";

function Snippet({ title, text }: { title: string; text: string }) {
  const [done, setDone] = useState(false);
  const copy = async () => {
    try { await navigator.clipboard.writeText(text); setDone(true); setTimeout(() => setDone(false), 1500); } catch { /* the text is selectable */ }
  };
  return (
    <div className="mt-3">
      <div className="mb-1 flex items-center justify-between text-sm"><span className="text-mute">{title}</span>
        <button className="rounded border border-line px-2 py-0.5 text-xs hover:border-accent" onClick={copy}>{done ? "Copied" : "Copy"}</button></div>
      <pre className="overflow-x-auto rounded bg-ink p-3 font-mono text-xs" tabIndex={0}>{text}</pre>
    </div>
  );
}

const WORKFLOW = `name: Agent check
on: [pull_request]
jobs:
  agentscope:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: maazkhan211/AgentScope/action@v0.1.0   # pin a release; @main is the moving development version
        with:
          agent-cmd: python agent.py
          tasks: extract-invoice,qa-knowledge-base
          baseline: agentscope-baseline.json
          max-drop: "0.05"`;

const AGENT = `from agentscope.adapters.sdk import serve

def handle(request, steps):
    # request: {"task": "extract-invoice", "case_input": {"prompt": "..."}, "model": "..."}
    return {"answer": my_agent(request["case_input"]["prompt"])}

if __name__ == "__main__":
    serve(handle)`;

export default function Badges() {
  const { data, error } = useData<BadgeIndex>("badges/index.json");
  const [agent, setAgent] = useState("");
  const [metric, setMetric] = useState("reliability");
  if (!data) return <Loading error={error} />;

  const agents = [...new Set(data.badges.map((b) => `${b.agent}|${b.model}`))];
  const key = agent || agents[0] || "|";
  const [a, m] = key.split("|");
  const pick = data.badges.find((b) => b.agent === a && b.model === m && b.metric === metric);
  const url = pick ? `${SITE}/data/${pick.file}` : "";
  const local = pick ? `${import.meta.env.BASE_URL}data/${pick.file}` : "";
  const alt = pick ? `${data.metrics[metric]}: ${pct(pick.value)}` : "";

  return (
    <>
      <PageTitle title="Badges and CI" sub="Show a benchmark result in a README, or test your own agent on every pull request and fail the build when it gets worse." />

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <h2 className="font-medium">Badge for a benchmarked agent</h2>
          <p className="mb-3 text-sm text-mute">Static SVG files made by the exporter, so they cost nothing and never change until the benchmark is re-run. They report this site&apos;s benchmark, not your own repository. Agents that did not run every task have no badge, because a score over fewer tasks is not comparable.</p>
          <div className="flex flex-wrap gap-3 text-sm">
            <label><span className="mb-1 block text-mute">Agent and model</span>
              <select className="rounded border border-line bg-panel px-2 py-1.5" value={key} onChange={(e) => setAgent(e.target.value)}>
                {agents.map((k) => <option key={k} value={k}>{k.replace("|", " on ")}</option>)}
              </select></label>
            <label><span className="mb-1 block text-mute">Metric</span>
              <select className="rounded border border-line bg-panel px-2 py-1.5" value={metric} onChange={(e) => setMetric(e.target.value)}>
                {Object.entries(data.metrics).map(([k, v]) => <option key={k} value={k}>{v.replace("AgentScope ", "")}</option>)}
              </select></label>
          </div>
          {pick ? (
            <>
              <div className="mt-4 rounded bg-ink p-4"><img src={local} alt={alt} height={20} /></div>
              <Snippet title="Markdown" text={`[![${alt}](${url})](${SITE}/#/leaderboard)`} />
              <Snippet title="HTML" text={`<a href="${SITE}/#/leaderboard"><img src="${url}" alt="${alt}"></a>`} />
            </>
          ) : <p className="mt-4 text-sm text-mute">No badge for this combination (that metric needs at least 2 repetitions).</p>}
        </Card>

        <Card>
          <h2 className="font-medium">Test your own agent in CI</h2>
          <ol className="mt-2 list-decimal space-y-2 pl-5 text-sm text-mute">
            <li>Make your agent a small worker (it can call any model or API you like):</li>
          </ol>
          <Snippet title="agent.py" text={AGENT} />
          <ol start={2} className="mt-3 list-decimal space-y-2 pl-5 text-sm text-mute">
            <li>Run once with <code className="font-mono">update-baseline: "true"</code> (or <code className="font-mono">agentscope ci-run --update-baseline</code>) and commit the baseline file.</li>
            <li>Add the check. It fails the job if quality drops by more than <code className="font-mono">max-drop</code>:</li>
          </ol>
          <Snippet title=".github/workflows/agentscope.yml" text={WORKFLOW} />
        </Card>
      </div>

      <Card className="mt-6 border-warn/40">
        <h2 className="font-medium">Before you rely on it</h2>
        <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-mute">
          <li><b>Noise.</b> Cases are fixed, so a score change comes from your agent, but an agent that is itself random moves a little between runs. The report says when the baseline falls inside the new 95% interval, which means a drop may be noise. Use more cases, repetitions or a low temperature.</li>
          <li><b>Secrets.</b> Your agent receives no environment variables unless you list them in <code className="font-mono">pass-env</code>. Do that only for trusted events, never for pull requests from forks.</li>
          <li><b>Scope.</b> It checks the built-in synthetic tasks (extraction, Q&amp;A over documents, tool use, summaries, triage). A pass means your agent did not get worse on those, not that it is good on your real data.</li>
          <li><b>Availability.</b> The action lives in <a className="text-accent underline" href={REPO}>the repository</a> and can be used by others once that is public.</li>
          <li><b>Exit codes.</b> 0 passed, 1 quality regressed, 2 the check itself could not run (for example a baseline made with different settings).</li>
        </ul>
      </Card>
    </>
  );
}
