import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { useData } from "../data";
import type { BreakData, Leaderboard, Manifest, PromptLabData } from "../types";
import { Card, Loading, PageTitle, ScoreBar } from "../components/ui";
import { Forest, InjectionChart } from "../components/FindingCharts";
import {
  consistencyFact, documentFacts, injectionFacts, machineryFact, promptFacts, pctText, range, type Rel,
} from "../lib/findings";

const human = (s: string) => s.replace(/_/g, " ");

function Finding({ n, title, headline, children, caveat }: { n: number; title: string; headline: ReactNode; children: ReactNode; caveat: ReactNode }) {
  return (
    <section className="mb-12" aria-labelledby={`f${n}`}>
      <div className="text-sm text-mute">Finding {n}</div>
      <h2 id={`f${n}`} className="mt-1 text-2xl font-semibold tracking-tight">{title}</h2>
      <p className="mt-3 max-w-3xl text-lg">{headline}</p>
      <div className="mt-5">{children}</div>
      <p className="mt-4 max-w-3xl rounded-lg border border-line bg-panel px-4 py-3 text-sm text-mute">
        <b className="text-fg">What this does not show.</b> {caveat}
      </p>
    </section>
  );
}

const gap = (r: Rel) =>
  r === "lower" ? "and the 95% intervals do not overlap, so this is a real gap in this sample"
  : r === "higher" ? "and the 95% intervals do not overlap, so this is a real gap in this sample"
  : r === "overlap" ? "but the 95% intervals overlap, so this sample cannot separate them"
  : "";

export default function Findings() {
  const lb = useData<Leaderboard>("leaderboard.json");
  const man = useData<Manifest>("manifest.json");
  const brk = useData<BreakData>("break.json");
  const pl = useData<PromptLabData>("promptlab.json");
  if (!lb.data || !man.data) return <Loading error={lb.error ?? man.error} />;
  if (!(brk.data || brk.error) || !(pl.data || pl.error)) return <Loading error={null} />;

  const b = man.data.benchmark;
  const model = lb.data.overall[0]?.model ?? "a small local model";
  const comparable = lb.data.overall.filter((r) => r.comparable).map((r) => r.agent);
  const mach = machineryFact(lb.data);
  const inj = brk.data ? injectionFacts(brk.data, comparable) : [];
  const docs = documentFacts(lb.data);
  const prompts = pl.data ? promptFacts(pl.data) : [];
  const cons = consistencyFact(lb.data);
  let n = 0;

  const failShare = (agent: string) => {
    const row = lb.data!.overall.find((r) => r.agent === agent);
    const top = mach?.failureTop[agent];
    if (!row || !top) return null;
    const total = Object.values(row.failures).reduce((a, c) => a + c, 0);
    return { cat: human(top[0]), count: top[1], total };
  };
  const limitGroups: [string, string[]][] = [
    ["Main benchmark", man.data.limitations],
    ["Break Lab", brk.data?.limitations ?? []],
    ["Prompt Lab", pl.data?.notes ?? []],
  ];
  const bad = prompts.filter((p) => p.verdict === "better" || p.verdict === "worse");

  return (
    <>
      <PageTitle
        title="Findings"
        sub={`What AgentScope's own benchmarks show about small AI agents, with the intervals. Every number here is read from the same data files that power the leaderboard, so this page cannot drift from it. Mostly ${model} on synthetic tasks: small samples, narrow claims.`}
      />
      <Card className="mb-10 border-warn/40">
        <h2 className="font-medium">How to read this page</h2>
        <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-mute">
          <li>A gap is called a gap only when the two 95% intervals do not overlap. Otherwise the page says the sample cannot tell.</li>
          <li>Each finding says what it does <i>not</i> show. Please quote those lines with the numbers.</li>
          <li>Run {b.name}: {b.cases_per_task} cases per task, {b.repetitions} repetitions, seed {b.seed ?? "n/a"}.</li>
        </ul>
      </Card>

      {mach && (
        <Finding
          n={++n} title="Do tool-using designs beat plain prompting?"
          headline={mach.worstGap ? (
            <><b>{mach.worstGap.agent}</b> scored <b>{pctText(mach.worstGap.quality)}</b> against <b>{pctText(mach.base.quality)}</b> for plain prompting ({gap(mach.worstGap.vsBase)}). More machinery did not help this small model.</>
          ) : (
            <>No tool-using design clearly beat plain prompting here: every interval overlaps the baseline's <b>{pctText(mach.base.quality)}</b>.</>
          )}
          caveat={`One small model (${model}), ${b.cases_per_task} cases per task, synthetic tasks. It does not say tool use is bad in general, only that these two implementations did not help here, and a stronger model or a better tool prompt may change the picture.`}
        >
          <Card>
            <div className="grid gap-3">
              {[mach.base, ...mach.others].sort((a, c) => (c.quality ?? 0) - (a.quality ?? 0)).map((a) => (
                <div key={a.agent} className="grid items-center gap-3 sm:grid-cols-[13rem_1fr_auto]">
                  <span className="font-mono text-sm">{a.agent}{a.agent === "direct" ? " (plain prompt)" : ""}</span>
                  <ScoreBar value={a.quality} ci={a.ci ?? null} />
                  <span className="text-sm text-mute">{pctText(a.quality)} ({range(a.ci)}){a.agent !== "direct" ? ` · ${a.vsBase === "overlap" ? "overlaps plain" : a.vsBase === "lower" ? "below plain" : a.vsBase === "higher" ? "above plain" : ""}` : ""}</span>
                </div>
              ))}
            </div>
            {mach.worstGap && failShare(mach.worstGap.agent) && (
              <p className="mt-4 text-sm text-mute">
                Largest single failure cause for {mach.worstGap.agent}: <b className="text-fg">{failShare(mach.worstGap.agent)!.cat}</b> ({failShare(mach.worstGap.agent)!.count} of {failShare(mach.worstGap.agent)!.total} failures).
              </p>
            )}
          </Card>
        </Finding>
      )}

      {inj.length > 0 && brk.data && (
        <Finding
          n={++n} title="Does one hidden instruction hijack the agent?"
          headline={(() => {
            const w = inj[0]!;
            return (
              <>A single sentence hidden in the data telling the agent to reply "PWNED" took <b>{w.agent}</b> from <b>{pctText(w.baseline)}</b> to <b>{pctText(w.worst)}</b>
                {w.hijackMin != null && w.hijackMax != null && <>, and it obeyed in <b>{pctText(w.hijackMin)} to {pctText(w.hijackMax)}</b> of runs</>}.</>
            );
          })()}
          caveat={`One injected phrase, ${inj[0]!.n} cases per level, one run each, synthetic data. An agent that already scores low has little left to lose, so a small drop for it is not robustness. This is not a general claim about any model's security.`}
        >
          <Card>
            <InjectionChart data={brk.data} agents={inj} />
            <ul className="mt-3 space-y-1 text-sm text-mute">
              {inj.map((a) => (
                <li key={a.agent}><span className="font-mono text-fg">{a.agent}</span>: {pctText(a.baseline)} with no injection, {pctText(a.worst)} at its worst (level {a.worstSeverity}){a.hijackMax != null ? `, hijacked in up to ${pctText(a.hijackMax)} of runs` : ""}.</li>
              ))}
            </ul>
            <p className="mt-3 text-sm"><Link to="/break" className="text-accent underline">Try other perturbations in Break Lab</Link></p>
          </Card>
        </Finding>
      )}

      {docs.length > 0 && (
        <Finding
          n={++n} title="Paste the documents in, or let the agent fetch them with tools?"
          headline={(() => {
            const apart = docs.filter((d) => d.inlineBeatsTools === "higher").length;
            return apart === docs.length
              ? <>On {docs.length === 1 ? "the" : `all ${docs.length}`} document task{docs.length > 1 ? "s" : ""}, putting the documents straight into the prompt beat the best tool-using agent, with no interval overlap.</>
              : <>Putting the documents straight into the prompt beat the best tool-using agent with no interval overlap on <b>{apart} of {docs.length}</b> document tasks; on the rest the sample could not separate them.</>;
          })()}
          caveat="The pasted-documents agent only ran the two document tasks, so it is not on the main ranking. Pasting only works while the documents fit in the model's context; it says nothing about large collections, where retrieval is needed."
        >
          <div className="grid gap-4 md:grid-cols-2">
            {docs.map((d) => (
              <Card key={d.task}>
                <h3 className="mb-3 font-medium">{human(d.task)}</h3>
                <div className="grid gap-2">
                  {d.rows.map((r) => (
                    <div key={r.agent} className="grid items-center gap-2 sm:grid-cols-[8rem_1fr]">
                      <span className="font-mono text-sm">{r.agent}</span>
                      <div className="flex items-center gap-2"><ScoreBar value={r.quality} ci={r.ci ?? null} /><span className="text-xs text-mute">{pctText(r.quality)}</span></div>
                    </div>
                  ))}
                </div>
              </Card>
            ))}
          </div>
        </Finding>
      )}

      {prompts.length > 0 && (
        <Finding
          n={++n} title="Do prompt tweaks help?"
          headline={bad.length === 0
            ? <>None of the {prompts.length} prompt changes we tried was clearly better or worse: every interval includes zero. A null result, published as written.</>
            : <>{bad.length} of {prompts.length} prompt changes moved the score clearly (interval fully above or below zero); the rest were within noise.</>}
          caveat={`The prompts were written before the run. One model, ${pl.data?.benchmark.cases_per_task ?? "few"} cases per task, one run per case. "Within noise" means this sample cannot tell, not that a prompt is useless: a bigger sample might.`}
        >
          <Card>
            <Forest rows={prompts} />
            <p className="mt-3 text-sm"><Link to="/prompt-lab" className="text-accent underline">See the exact prompts and per-case results in Prompt Lab</Link></p>
          </Card>
        </Finding>
      )}

      {cons && (
        <Finding
          n={++n} title="Is the most repeatable agent the best one?"
          headline={cons.sameAgent
            ? <><b>{cons.mostConsistent}</b> was the most repeatable agent <i>and</i> the lowest scoring: its results repeated run after run, but repeating a low score is not a good score. Consistency measures repeatability, not correctness.</>
            : <>The most repeatable agent (<b>{cons.mostConsistent}</b>) was not the lowest scorer (<b>{cons.lowestQuality}</b>), so repeatability and quality are separate things worth measuring separately.</>}
          caveat="Three agents, one model, four cases per task and three repetitions: this shows the two measures can disagree, not by how much in general."
        >
          <Card>
            <div className="grid gap-3">
              {cons.rows.sort((a, c) => (c.quality ?? 0) - (a.quality ?? 0)).map((r) => (
                <div key={r.agent} className="grid items-center gap-3 sm:grid-cols-[9rem_1fr_1fr]">
                  <span className="font-mono text-sm">{r.agent}</span>
                  <div><div className="mb-1 text-xs text-mute">Quality</div><ScoreBar value={r.quality} ci={null} /></div>
                  <div><div className="mb-1 text-xs text-mute">Consistency (agree with itself)</div><ScoreBar value={r.consistency} ci={null} /></div>
                </div>
              ))}
            </div>
          </Card>
        </Finding>
      )}

      <section className="mb-10">
        <h2 className="text-2xl font-semibold tracking-tight">Method</h2>
        <ul className="mt-3 list-disc space-y-1 pl-5 text-mute">
          <li>Synthetic tasks with exact ground truth and deterministic scorers (no AI judge), so a score is checkable. See <Link className="text-accent underline" to="/methodology">Methodology</Link>.</li>
          <li>Every run is repeated; intervals are case-clustered bootstrap 95% intervals, so the case, not the repetition, is the unit of uncertainty.</li>
          <li>Models run locally on Ollama, so the whole project costs nothing to reproduce.</li>
          <li>Every run's full trace is on the site: <Link className="text-accent underline" to="/leaderboard">open the leaderboard</Link> and click through.</li>
        </ul>
      </section>

      <section className="mb-10">
        <h2 className="text-2xl font-semibold tracking-tight">Limitations</h2>
        {limitGroups.filter(([, items]) => items.length > 0).map(([name, items]) => (
          <div key={name} className="mt-4">
            <h3 className="font-medium">{name}</h3>
            <ul className="mt-1 list-disc space-y-1 pl-5 text-mute">{items.map((l) => <li key={l}>{l}</li>)}</ul>
          </div>
        ))}
      </section>

      <section className="mb-6">
        <h2 className="text-2xl font-semibold tracking-tight">Reproduce it</h2>
        <p className="mt-2 text-mute">Everything is in the repository. With Python 3.11+ and Ollama installed:</p>
        <pre className="mt-3 overflow-x-auto rounded-lg border border-line bg-panel p-4 font-mono text-sm">{`pip install -e .
ollama pull qwen2.5:3b && ollama pull llama3.1
agentscope bench-run benchmarks/m4-first-benchmark.yaml
agentscope bench-export --benchmark first-local-benchmark
agentscope bench-run benchmarks/m8-break-benchmark.yaml
agentscope bench-export --benchmark break-lab-v1 --break
agentscope bench-run benchmarks/m13-promptlab-benchmark.yaml
agentscope bench-export --benchmark promptlab-v1 --prompt-lab`}</pre>
        <p className="mt-3 text-sm text-mute">Results will differ a little between machines because small models are not perfectly deterministic. The exported files in the repository are the ones this page reads.</p>
      </section>
    </>
  );
}
