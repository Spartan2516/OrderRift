import { useMemo } from "react";
import { show, stateRows } from "../lib/workflow";
import type { Comparison, Effect, Step } from "../types";

export interface ScheduleOption {
  key: string;
  label: string;
  schedule: string[];
}

interface Props {
  comparison: Comparison;
  options: ScheduleOption[];
  keyA: string;
  keyB: string;
  step: number;
  onPick: (side: "a" | "b", key: string) => void;
  onStep: (step: number) => void;
}

function StepCard({
  step,
  index,
  current,
  diverges,
  onSelect,
}: {
  step: Step;
  index: number;
  current: number;
  diverges: boolean;
  onSelect: () => void;
}) {
  const phase = index < current ? "done" : index === current ? "now" : "later";
  return (
    <li className={`step ${phase}${diverges ? " diverges" : ""}`}>
      <button
        type="button"
        onClick={onSelect}
        aria-current={phase === "now" ? "step" : undefined}
      >
        <span className="step-number">{index}</span>
        <span className="step-name">{step.action}</span>
        {diverges && <span className="flag">diverges here</span>}
        {step.status !== "ok" && <span className={`status ${step.status}`}>{step.status}</span>}
      </button>
      {phase === "now" && (
        <dl className="step-detail">
          {step.reads.map((r, i) => (
            <div key={`r${i}`}>
              <dt>read</dt>
              <dd>
                {r.path} = {show(r.exists ? r.value : undefined)}
              </dd>
            </div>
          ))}
          {step.writes.map((w, i) => (
            <div key={`w${i}`}>
              <dt>wrote</dt>
              <dd>
                {w.path} = {w.exists ? show(w.value) : "deleted"}
              </dd>
            </div>
          ))}
          {step.effects.map((e, i) => (
            <div key={`e${i}`}>
              <dt>effect</dt>
              <dd>{effectText(e)}</dd>
            </div>
          ))}
          <div>
            <dt>{step.error ? "error" : "returned"}</dt>
            <dd>{step.error ?? show(step.result)}</dd>
          </div>
        </dl>
      )}
    </li>
  );
}

const effectText = (e: Effect) =>
  `${e.channel}${e.stream ? `[${e.stream}]` : ""} ${show(e.payload)}`;

export function ScheduleCompare(props: Props) {
  const { comparison, options, step, onPick, onStep } = props;
  const last = comparison.a.steps.length;
  const divergence = comparison.first_divergence;
  const rows = useMemo(() => {
    const stateAt = (side: "a" | "b") => comparison[side].steps[step - 1]!.state_after;
    return stateRows(stateAt("a"), stateAt("b"));
  }, [comparison, step]);
  // Partway through, the schedules may have run different actions, so differences are expected.
  const executed = (side: "a" | "b") => comparison[side].schedule.slice(0, step).sort().join();
  const midRun = executed("a") !== executed("b");
  const sides = [
    { side: "a" as const, label: "Schedule A", picked: props.keyA },
    { side: "b" as const, label: "Schedule B", picked: props.keyB },
  ];
  const effectsSoFar = (side: "a" | "b") =>
    comparison[side].steps.slice(0, step).flatMap((s) => s.effects);

  // A divergence belongs to one action, or to the combined state after both runs did equal work.
  const isDivergent = (s: Step, index: number) =>
    divergence !== null &&
    (divergence.difference.action === null
      ? index === divergence.after_steps
      : s.action === divergence.difference.action);

  return (
    <section className="panel" aria-labelledby="compare-heading">
      <h2 id="compare-heading">Compare schedules</h2>
      <p className={divergence ? "divergence" : "agreement"} data-testid="divergence">
        {divergence ? (
          <>
            <strong>First divergence, after step {divergence.after_steps}.</strong>{" "}
            {divergence.explanation}
          </>
        ) : (

          "These two schedules produce the same outcome."
        )}
      </p>

      <div className="stepper">
        <button type="button" onClick={() => onStep(step - 1)} disabled={step <= 1}>
          Back
        </button>
        <input
          type="range"
          min={1}
          max={last}
          value={step}
          onChange={(e) => onStep(Number(e.target.value))}
          aria-label="Step"
        />
        <button type="button" onClick={() => onStep(step + 1)} disabled={step >= last}>
          Next
        </button>
        <span className="step-count">
          Step {step} of {last}
        </span>
        {divergence && step !== divergence.after_steps && (
          <button type="button" onClick={() => onStep(divergence.after_steps)}>
            Go to divergence
          </button>
        )}
      </div>

      <div className="tracks">
        {sides.map(({ side, label, picked }) => (
          <div key={side} className={`track track-${side}`}>
            <label className="track-head">
              <span>{label}</span>
              <select
                aria-label={label}
                value={picked}
                onChange={(e) => onPick(side, e.target.value)}
              >
                {options.map((o) => (
                  <option key={o.key} value={o.key}>
                    {o.label}
                  </option>
                ))}
              </select>
            </label>
            <ol className="steps">
              {comparison[side].steps.map((s, i) => (
                <StepCard
                  key={s.action}
                  step={s}
                  index={i + 1}
                  current={step}
                  diverges={isDivergent(s, i + 1)}
                  onSelect={() => onStep(i + 1)}
                />
              ))}
            </ol>
          </div>
        ))}
      </div>

      <div className="table-scroll">
        <table className={`state-table${midRun ? " mid-run" : ""}`}>
          <caption>
            State after step {step}
            {midRun && (
              <span className="muted">
                {" "}
                (the schedules have run different actions so far, so differences are expected)
              </span>
            )}
          </caption>
          <thead>
            <tr>
              <th scope="col">Path</th>
              <th scope="col" className="col-a">
                A
              </th>
              <th scope="col" className="col-b">
                B
              </th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.path} className={row.differs ? "differs" : undefined}>
                <th scope="row">{row.path}</th>
                <td className={row.a === undefined ? "unset" : undefined}>{show(row.a)}</td>
                <td className={row.b === undefined ? "unset" : undefined}>{show(row.b)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <h3>Simulated effects so far</h3>
      <div className="effects">
        {sides.map(({ side }) => {
          const effects = effectsSoFar(side);
          return (
            <ul key={side} className={`effect-list track-${side}`} aria-label={`Effects in ${side}`}>
              {effects.length === 0 && <li className="none">No effects yet</li>}
              {effects.map((e, i) => (
                <li key={i}>{effectText(e)}</li>
              ))}
            </ul>
          );
        })}
      </div>
    </section>
  );
}
