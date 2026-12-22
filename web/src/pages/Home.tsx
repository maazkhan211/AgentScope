import { Link } from "react-router-dom";
import { useData } from "../data";
import type { Leaderboard, Manifest } from "../types";
import { Card, Loading } from "../components/ui";
import { pct } from "../format";

export default function Home() {
  const m = useData<Manifest>("manifest.json");
  const lb = useData<Leaderboard>("leaderboard.json");
  const top = lb.data?.overall.filter((r) => r.comparable).sort((a, b) => (b.reliability ?? 0) - (a.reliability ?? 0))[0];
  return (
    <>
      <section className="py-10">
        <h1 className="max-w-3xl text-5xl font-semibold leading-tight tracking-tight">
          Which AI agent is <span className="text-accent">actually reliable</span>?
        </h1>
        <p className="mt-5 max-w-2xl text-lg text-mute">
          AgentScope runs the same tasks through different agent designs, repeats every run, and
          shows accuracy, consistency, failures and full step-by-step traces. Free, open, and honest
          about its uncertainty.
        </p>
        <div className="mt-8 flex gap-3">
          <Link to="/leaderboard" className="rounded-lg bg-accent px-5 py-2.5 font-medium text-accent-fg">See the leaderboard</Link>
          <Link to="/arena" className="rounded-lg border border-line px-5 py-2.5">Watch agents race</Link>
        </div>
      </section>
      {m.error ? <Loading error={m.error} /> : !m.data ? <Loading error={null} /> : (
        <section className="grid gap-4 sm:grid-cols-4" aria-label="Benchmark summary">
          {[
            ["Runs", m.data.counts.runs],
            ["Cases", m.data.counts.cases],
            ["Agents", m.data.counts.agents],
            ["Models", m.data.counts.models],
          ].map(([k, v]) => (
            <Card key={k}><div className="text-3xl font-semibold tabular-nums">{v}</div><div className="text-sm text-mute">{k}</div></Card>
          ))}
        </section>
      )}
      {top && (
        <Card className="mt-6">
          <div className="text-sm text-mute">Most reliable overall in this benchmark</div>
          <div className="mt-1 text-xl font-medium">{top.agent} <span className="text-mute">on {top.model}</span></div>
          <div className="mt-1 text-mute">Reliability {pct(top.reliability)}. Small sample: see the confidence intervals before drawing conclusions.</div>
        </Card>
      )}
    </>
  );
}
