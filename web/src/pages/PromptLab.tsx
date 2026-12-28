import { useMemo } from "react";
import { useData } from "../data";
import type { PromptLabData, PromptLabExperiment } from "../types";
import { Card, Loading, PageTitle, ScoreBar } from "../components/ui";
import { diffWords } from "../lib/diff";

const VERDICT: Record<PromptLabExperiment["effect"]["verdict"], { text: string; tone: string }> = {
  better: { text: "Better: the interval of the change is above zero", tone: "text-accent" },
  worse: { text: "Worse: the interval of the change is below zero", tone: "text-bad" },
  within_noise: { text: "Within noise: the interval includes zero, so this sample cannot tell", tone: "text-mute" },
  too_few_cases: { text: "Too few cases to judge", tone: "text-mute" },
};

const signed = (x: number | null) => (x == null ? "n/a" : `${x > 0 ? "+" : ""}${(x * 100).toFixed(1)} pts`);

function PromptDiff({ before, after }: { before: string; after: string }) {
  const segs = useMemo(() => diffWords(before, after), [before, after]);
  return (
    <pre className="whitespace-pre-wrap rounded-lg border border-line bg-ink p-3 text-sm leading-relaxed" aria-label="Prompt with added text highlighted">
      {segs.map((s, i) =>
        s.changed ? <mark key={i} className="rounded bg-accent/25 px-0.5 text-fg">{s.text}</mark> : <span key={i}>{s.text}</span>,
      )}
    </pre>
  );
}

function Failures({ f }: { f: Record<string, number> }) {
  const e = Object.entries(f);
  if (!e.length) return <span className="text-mute">none</span>;
  return <>{e.map(([k, n]) => `${k.replace(/_/g, " ")} ${n}`).join(", ")}</>;
}

function Experiment({ x }: { x: PromptLabExperiment }) {
  const v = VERDICT[x.effect.verdict];
  const e = x.effect;
  return (
    <Card className="mb-5">
      <h3 className="text-lg font-medium">
        <span className="font-mono">{x.base.agent}</span> → <span className="font-mono">{x.variant.agent}</span>{" "}
        <span className="text-sm font-normal text-mute">on {x.model}</span>
      </h3>
      <p className="mt-1 text-sm text-mute">The highlighted words are the only difference between the two prompts.</p>
      <div className="mt-3"><PromptDiff before={x.base.system_prompt} after={x.variant.system_prompt} /></div>

      <div className="mt-4 grid gap-4 md:grid-cols-2">
        {[x.base, x.variant].map((s, i) => (
          <div key={s.agent} className="rounded-lg border border-line p-3">
            <div className="mb-2 text-sm text-mute">{i === 0 ? "Original prompt" : "Changed prompt"}: <span className="font-mono text-fg">{s.agent}</span></div>
            <ScoreBar value={s.quality} ci={s.quality_ci95} />
            <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-sm">
              <dt className="text-mute">Why it failed</dt><dd><Failures f={s.failures} /></dd>
              <dt className="text-mute">Output tokens</dt><dd>{s.tokens_out_mean?.toFixed(0) ?? "n/a"} on average</dd>
            </dl>
          </div>
        ))}
      </div>

      <div className="mt-4 rounded-lg border border-line p-3">
        <div className={`font-medium ${v.tone}`}>{v.text}</div>
        <p className="mt-1 text-sm">
          Score change: <b>{signed(e.delta)}</b>
          {e.delta_ci95 && <span className="text-mute"> (95% interval {signed(e.delta_ci95[0])} to {signed(e.delta_ci95[1])}, {e.n_cases} cases)</span>}
          . The changed prompt did better on <b>{e.wins}</b> cases, worse on <b>{e.losses}</b>, and the same on <b>{e.ties}</b>.
        </p>
      </div>
    </Card>
  );
}

export default function PromptLab() {
  const { data, error } = useData<PromptLabData>("promptlab.json");
  if (error)
    return (
      <>
        <PageTitle title="Prompt Lab" sub="Does changing a prompt change the score? Measured, with intervals." />
        <Card><p>Not exported yet.</p>
          <p className="mt-2 text-sm text-mute">Run <code className="font-mono">agentscope bench-run benchmarks/m13-promptlab-benchmark.yaml</code>, then <code className="font-mono">agentscope bench-export --benchmark promptlab-v1 --prompt-lab</code>.</p></Card>
      </>
    );
  if (!data) return <Loading error={null} />;
  return (
    <>
      <PageTitle
        title="Prompt Lab: does a prompt change really help?"
        sub="The same agent, model and cases, with only the prompt changed. The score change is measured case by case, with a 95% interval, so a lucky run is not mistaken for an improvement."
      />
      {data.tasks.map((t) => {
        const xs = data.experiments.filter((x) => x.task === t.id);
        if (!xs.length) return null;
        return (
          <section key={t.id} className="mb-8">
            <h2 className="mb-3 text-xl font-medium">{t.title}</h2>
            {xs.map((x) => <Experiment key={`${x.base.agent}-${x.variant.agent}`} x={x} />)}
          </section>
        );
      })}
      <Card className="mt-6 border-warn/40">
        <h2 className="font-medium">How to read this</h2>
        <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-mute">
          <li>{data.benchmark.cases_per_task} cases per task, {data.benchmark.repetitions} run per case, at temperature 0.</li>
          {data.notes.map((n) => <li key={n}>{n}</li>)}
        </ul>
      </Card>
    </>
  );
}
