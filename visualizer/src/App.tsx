import { useCallback, useEffect, useRef, useState } from "react";
import { analyze, ApiError, compare, fetchInfo, HOSTED } from "./api";
import { Assertions, BeforeAfter, Suggestions, Summary } from "./components/Findings";
import { GraphView } from "./components/GraphView";
import { ScheduleCompare, type ScheduleOption } from "./components/ScheduleCompare";
import { addDependencies, topologicalOrder } from "./lib/workflow";
import type { Comparison, Dependency, Info, Report, Suggestion, Workflow } from "./types";

const DEFAULT_EXAMPLE = "invoice-update-send";
const CUSTOM = "";
const MAX_LIMIT = 50_000;

interface Session {
  workflow: Workflow;
  report: Report;
  options: ScheduleOption[];
  comparison: Comparison;
  keyA: string;
  keyB: string;
  step: number;
  /** Set while a suggestion is applied, so its effect can be compared and undone. */
  original: { workflow: Workflow; report: Report } | null;
  added: Dependency[];
}

function scheduleOptions(workflow: Workflow, report: Report): ScheduleOption[] {
  const ce = report.counterexample;
  return [
    ...(ce
      ? [
          { key: "ce-a", label: "Counterexample A", schedule: ce.a.schedule },
          { key: "ce-b", label: "Counterexample B", schedule: ce.b.schedule },
        ]
      : []),
    {
      key: "first",
      label: "Declaration order",
      schedule: topologicalOrder(workflow.actions, "first"),
    },
    {
      key: "last",
      label: "Reverse declaration order",
      schedule: topologicalOrder(workflow.actions, "last"),
    },
    ...report.outcomes.map((o) => ({
      key: o.id,
      label: `Outcome ${o.id} (${o.schedules.toLocaleString("en-US")} orders)`,
      schedule: o.example_schedule,
    })),
  ];
}

const startStep = (c: Comparison) => c.first_divergence?.after_steps ?? 1;

export function App() {
  const [info, setInfo] = useState<Info | null>(null);
  const [selected, setSelected] = useState(DEFAULT_EXAMPLE);
  const [session, setSession] = useState<Session | null>(null);
  const [limit, setLimit] = useState(10_000);
  const [seed, setSeed] = useState(0);
  const [busy, setBusy] = useState(false);
  const [problems, setProblems] = useState<string[]>([]);
  const [draft, setDraft] = useState("");
  const editor = useRef<HTMLDialogElement>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const latest = useRef(0);

  /** Run a request. Results of superseded requests are dropped. Resolves to true on success. */
  const attempt = useCallback(async (work: () => Promise<() => void>): Promise<boolean> => {
    const ticket = ++latest.current;
    setBusy(true);
    setProblems([]);
    try {
      const commit = await work();
      if (ticket !== latest.current) return false;
      commit();
      return true;
    } catch (error) {
      if (ticket === latest.current) {
        setProblems(error instanceof ApiError ? error.problems : [String(error)]);
      }
      return false;
    } finally {
      if (ticket === latest.current) setBusy(false);
    }
  }, []);

  const run = useCallback(
    (
      workflow: Workflow,
      limits: { limit: number; seed: number },
      applied: Pick<Session, "original" | "added"> = { original: null, added: [] },
    ) =>
      attempt(async () => {
        const report = await analyze(workflow, limits.limit, limits.seed);
        const options = scheduleOptions(workflow, report);
        const [keyA, keyB] = report.counterexample ? ["ce-a", "ce-b"] : ["first", "last"];
        const pick = (key: string) => options.find((o) => o.key === key)!.schedule;
        const comparison =
          report.counterexample ?? (await compare(workflow, pick(keyA!), pick(keyB!)));
        return () =>
          setSession({
            workflow,
            report,
            options,
            comparison,
            keyA: keyA!,
            keyB: keyB!,
            step: startStep(comparison),
            ...applied,
          });
      }),
    [attempt],
  );

  useEffect(() => {
    void attempt(async () => {
      const loaded = await fetchInfo();
      return () => setInfo(loaded);
    });
  }, [attempt]);

  const openExample = useCallback(
    (id: string) => {
      const example = info?.examples.find((e) => e.id === id);
      if (!example) return;
      const { id: _id, ...workflow } = example;
      setSelected(id);
      void run(workflow, { limit, seed });
    },
    [info, run, limit, seed],
  );

  const started = useRef(false);
  useEffect(() => {
    if (info && !started.current) {
      started.current = true;
      openExample(DEFAULT_EXAMPLE);
    }
  }, [info, openExample]);

  async function loadText(text: string): Promise<boolean> {
    let parsed: unknown;
    try {
      parsed = JSON.parse(text);
    } catch (error) {
      setProblems([`This is not valid JSON: ${(error as Error).message}`]);
      return false;
    }
    const ok = await run(parsed as Workflow, { limit, seed });
    if (ok) setSelected(CUSTOM);
    return ok;
  }

  async function openFile(file: File | undefined) {
    if (file) await loadText(await file.text());
    if (fileInput.current) fileInput.current.value = "";
  }

  function pickSchedule(side: "a" | "b", key: string) {
    if (!session) return;
    const keyA = side === "a" ? key : session.keyA;
    const keyB = side === "b" ? key : session.keyB;
    const schedule = (k: string) => session.options.find((o) => o.key === k)!.schedule;
    void attempt(async () => {
      const comparison = await compare(session.workflow, schedule(keyA), schedule(keyB));
      return () => setSession({ ...session, comparison, keyA, keyB, step: startStep(comparison) });
    });
  }

  function applySuggestion(suggestion: Suggestion) {
    if (!session) return;
    const added = [...session.added, ...suggestion.add_dependencies];
    const original = session.original ?? { workflow: session.workflow, report: session.report };
    void run(
      addDependencies(session.workflow, suggestion.add_dependencies),
      { limit, seed },
      { original, added },
    );
  }

  function download() {
    if (!session) return;
    const url = URL.createObjectURL(
      new Blob([JSON.stringify(session.workflow, null, 2) + "\n"], { type: "application/json" }),
    );
    const link = document.createElement("a");
    link.href = url;
    link.download = `${session.workflow.name}.json`;
    link.click();
    URL.revokeObjectURL(url);
  }

  const workflow = session?.workflow;
  return (
    <>
      <header className="topbar">
        <h1>
          <img src={`${import.meta.env.BASE_URL}favicon.svg`} alt="" width="24" height="24" />
          OrderRift
        </h1>
        <label>
          <span>Workflow</span>
          <select
            aria-label="Workflow"
            value={selected}
            onChange={(e) => openExample(e.target.value)}
            disabled={!info}
          >
            {selected === CUSTOM && <option value={CUSTOM}>Your workflow</option>}
            {info?.examples.map((e) => (
              <option key={e.id} value={e.id}>
                {e.title || e.id}
              </option>
            ))}
          </select>
        </label>
        <button type="button" onClick={() => fileInput.current?.click()}>
          Open file
        </button>
        <input
          ref={fileInput}
          type="file"
          accept=".json,application/json"
          hidden
          data-testid="file-input"
          onChange={(e) => void openFile(e.target.files?.[0])}
        />
        <button
          type="button"
          disabled={!workflow}
          onClick={() => {
            setDraft(JSON.stringify(workflow, null, 2));
            editor.current?.showModal();
          }}
        >
          Edit JSON
        </button>
        <form
          className="limits"
          onSubmit={(e) => {
            e.preventDefault();
            if (session) {
              const { original, added } = session;
              void run(session.workflow, { limit, seed }, { original, added });
            }
          }}
        >
          <label>
            <span>Order limit</span>
            <input
              type="number"
              min={1}
              max={MAX_LIMIT}
              required
              value={limit}
              onChange={(e) => setLimit(e.target.valueAsNumber || 1)}
            />
          </label>
          <label>
            <span>Seed</span>
            <input
              type="number"
              step={1}
              required
              value={seed}
              onChange={(e) => setSeed(Math.trunc(e.target.valueAsNumber) || 0)}
            />
          </label>
          <button type="submit" className="primary" disabled={busy || !session}>
            {busy ? "Exploring…" : "Explore"}
          </button>
        </form>
      </header>

      <main aria-busy={busy}>
        {problems.length > 0 && (
          <div className="problems" role="alert">
            <strong>The last request did not complete.</strong>
            <ul>
              {problems.map((p) => (
                <li key={p}>{p}</li>
              ))}
            </ul>
          </div>
        )}
        {!session && problems.length === 0 && (
          <p className="muted">
            {HOSTED
              ? "Starting Python in your browser. The first visit downloads about 15 MB."
              : "Loading…"}
          </p>
        )}
        {session && workflow && (
          <>
            <section className="intro">
              <h2>{workflow.title || workflow.name}</h2>
              {workflow.description && <p>{workflow.description}</p>}
              <Summary report={session.report} />
              {session.original && (
                <div className="applied">
                  <BeforeAfter before={session.original.report} after={session.report} />
                  <div className="applied-actions">
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void run(session.original!.workflow, { limit, seed })}
                    >
                      Undo
                    </button>
                    <button type="button" onClick={download}>
                      Download revised JSON
                    </button>
                  </div>
                </div>
              )}
            </section>

            <section className="panel" aria-labelledby="graph-heading">
              <h2 id="graph-heading">Dependency graph</h2>
              <GraphView
                actions={workflow.actions}
                race={session.report.counterexample?.racing_actions ?? null}
                added={session.added}
                currentA={session.comparison.a.schedule[session.step - 1]}
                currentB={session.comparison.b.schedule[session.step - 1]}
              />
              <ul className="legend">
                {workflow.actions.some((a) => a.depends_on?.length) && (
                  <li className="key-edge">Declared dependency</li>
                )}
                {session.report.counterexample && <li className="key-race">Isolated race</li>}
                {session.added.length > 0 && <li className="key-added">Added dependency</li>}
                <li className="key-tags">A and B mark the current step of each schedule</li>
              </ul>
            </section>

            <div className="columns">
              <Assertions report={session.report} />
              <Suggestions report={session.report} busy={busy} onApply={applySuggestion} />
            </div>

            <ScheduleCompare
              comparison={session.comparison}
              options={session.options}
              keyA={session.keyA}
              keyB={session.keyB}
              step={session.step}
              onPick={pickSchedule}
              onStep={(step) => setSession({ ...session, step })}
            />

            <footer>
              OrderRift explores orderings of modeled, atomic, simulated operations. It does not
              prove that real tools are safe, and it does not model threads inside a tool.
              {info && ` Version ${info.version}.`}
              {HOSTED && (
                <>
                  {" "}
                  This page runs the Python engine in your browser, so workflows you open are not
                  uploaded. <a href="https://github.com/Spartan2516/OrderRift">Source on GitHub</a>
                </>
              )}
            </footer>
          </>
        )}
      </main>

      <dialog ref={editor} aria-labelledby="editor-heading">
        <h2 id="editor-heading">Edit workflow JSON</h2>
        <textarea
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          spellCheck={false}
          aria-label="Workflow JSON"
        />
        {problems.length > 0 && (
          <ul className="problems">
            {problems.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
        )}
        <div className="dialog-actions">
          <button type="button" onClick={() => editor.current?.close()}>
            Cancel
          </button>
          <button
            type="button"
            className="primary"
            disabled={busy}
            onClick={async () => {
              if (await loadText(draft)) editor.current?.close();
            }}
          >
            Explore this workflow
          </button>
        </div>
      </dialog>
    </>
  );
}
