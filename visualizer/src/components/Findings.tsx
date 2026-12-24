import { formatCount } from "../lib/workflow";
import type { Report, Stats, Suggestion, Verdict } from "../types";

const VERDICTS: Record<Verdict, string> = {
  consistent: "Consistent",
  order_dependent: "Order dependent",
  assertion_failure: "Assertion failure",
  inconclusive: "Inconclusive",
};

export function VerdictBadge({ verdict }: { verdict: Verdict }) {
  return <span className={`badge ${verdict}`}>{VERDICTS[verdict]}</span>;
}

export function coverage(stats: Stats): string {
  const scope = stats.exhaustive ? "exhaustive" : "bounded";
  return `${stats.explored.toLocaleString("en-US")} of ${formatCount(stats.total_orders)} valid orders (${scope})`;
}

const failing = (report: Report) => report.assertions.filter((a) => a.failed_schedules > 0).length;

export function Summary({ report }: { report: Report }) {
  return (
    <div className="summary" data-testid="summary">
      <VerdictBadge verdict={report.verdict} />
      <p>{report.summary}</p>
      <dl className="facts">
        <div>
          <dt>Explored</dt>
          <dd>{coverage(report.exploration)}</dd>
        </div>
        <div>
          <dt>Distinct outcomes</dt>
          <dd>{report.distinct_outcomes.toLocaleString("en-US")}</dd>
        </div>
        <div>
          <dt>Orders that disagree with the baseline</dt>
          <dd>{report.inconsistent_schedules.toLocaleString("en-US")}</dd>
        </div>
      </dl>
    </div>
  );
}

export function BeforeAfter({ before, after }: { before: Report; after: Report }) {
  const rows: [string, (r: Report) => React.ReactNode][] = [
    ["Verdict", (r) => <VerdictBadge verdict={r.verdict} />],
    ["Explored", (r) => coverage(r.exploration)],
    ["Distinct outcomes", (r) => r.distinct_outcomes],
    ["Orders that disagree", (r) => r.inconsistent_schedules.toLocaleString("en-US")],
    ["Failing assertions", (r) => `${failing(r)} of ${r.assertions.length}`],
  ];
  return (
    <div className="table-scroll">
      <table className="before-after" data-testid="before-after">
        <caption>Effect of the added dependencies</caption>
        <thead>
          <tr>
            <td />
            <th scope="col">Before</th>
            <th scope="col">After</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(([label, cell]) => (
            <tr key={label}>
              <th scope="row">{label}</th>
              <td>{cell(before)}</td>
              <td>{cell(after)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function Assertions({ report }: { report: Report }) {
  return (
    <section className="panel" aria-labelledby="assertions-heading">
      <h2 id="assertions-heading">Assertions</h2>
      {report.assertions.length === 0 && (
        <p className="muted">
          This workflow has no assertions, so OrderRift can only check that outcomes agree.
        </p>
      )}
      <ul className="assertions">
        {report.assertions.map((a) => {
          const failed = a.failed_schedules > 0;
          return (
            <li key={a.index} className={failed ? "fail" : "pass"}>
              <span className="mark">{failed ? "Fail" : "Pass"}</span>
              <div>
                <p>{a.description}</p>
                {failed && (
                  <details>
                    <summary>
                      Fails in {a.failed_schedules.toLocaleString("en-US")} of{" "}
                      {(a.failed_schedules + a.passed_schedules).toLocaleString("en-US")} explored
                      orders
                    </summary>
                    {a.failures.map((f) => (
                      <div key={f.outcome} className="failure">
                        <p>
                          Outcome {f.outcome}: {f.detail}
                        </p>
                        <p className="order">{f.schedule.join(" → ")}</p>
                      </div>
                    ))}
                  </details>
                )}
              </div>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

interface SuggestionsProps {
  report: Report;
  busy: boolean;
  onApply: (suggestion: Suggestion) => void;
}

const STATUS = { verified: "Verified", unverified: "Not verified", rejected: "Rejected" };

export function Suggestions({ report, busy, onApply }: SuggestionsProps) {
  return (
    <section className="panel" aria-labelledby="suggestions-heading">
      <h2 id="suggestions-heading">Suggested dependencies</h2>
      {report.suggestions.length === 0 && (
        <p className="muted">{report.suggestion_note || "Nothing to fix."}</p>
      )}
      <ul className="suggestions">
        {report.suggestions.map((s) => (
          <li key={s.add_dependencies.map((d) => `${d.before}>${d.after}`).join()}>
            <div className="suggestion-head">
              <span className={`tagline ${s.status}`}>{STATUS[s.status]}</span>
              <button type="button" disabled={busy} onClick={() => onApply(s)}>
                Apply in simulation
              </button>
            </div>
            <ul className="edges">
              {s.add_dependencies.map((d) => (
                <li key={`${d.before}>${d.after}`}>
                  <code>{d.after}</code> depends on <code>{d.before}</code>
                </li>
              ))}
            </ul>
            <p className="muted">{s.reason}</p>
          </li>
        ))}
      </ul>
    </section>
  );
}
