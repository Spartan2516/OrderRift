# OrderRift

[![CI](https://github.com/Spartan2516/OrderRift/actions/workflows/ci.yml/badge.svg)](https://github.com/Spartan2516/OrderRift/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/Spartan2516/OrderRift/blob/main/LICENSE)

OrderRift finds AI agent workflows whose outcome depends on the order in which their tool calls
happen to run.

Agents often issue several tool calls at once. If nothing says that one call must wait for
another, any order is allowed, and some orders can be wrong. OrderRift runs a simulated version
of the workflow in every valid order, compares the results, and shows you two schedules that
disagree. It then looks for the missing dependency and checks the fix by exploring again.

It runs locally and deterministically. It needs no AI model, API key, account or GPU.

**[Try it in your browser](https://spartan2516.github.io/OrderRift/)**, with nothing to install.

![The visualizer steps through two schedules of an invoice workflow, highlights that the emailed amount differs, then applies a verified dependency](https://raw.githubusercontent.com/Spartan2516/OrderRift/main/docs/images/demo.gif)

## Quick start

You need Python 3.11 or newer.

```bash
git clone https://github.com/Spartan2516/OrderRift.git
cd OrderRift
python -m pip install .
orderrift demo
```

`orderrift demo` analyzes every bundled workflow. To look at one:

```bash
orderrift check example:invoice-update-send
```

```text
Update an invoice while sending it  [example:invoice-update-send]
  verdict      ORDER_DEPENDENT: Valid orders of the same actions produced different outcomes.
  explored     6 of 6 valid orders (exhaustive) in 0.002s
  outcomes     2 distinct; 3 orders disagree with the baseline
  assertion    FAILED in 3 of 6: The customer is emailed the corrected amount exactly once (...)
  race         update_invoice <-> send_invoice
    A: update_invoice -> send_invoice -> count_invoice
    B: send_invoice -> update_invoice -> count_invoice
    first divergence: send_invoice emitted email[billing@acme.example]/0/amount_cents = 135000
      in A but 120000 in B, because it read /invoices/INV-1042/amount_cents as 135000 in A and
      120000 in B.
  fix          [verified] send_invoice depends on update_invoice. Every remaining order was
               explored (3) with one outcome. All assertions passed.
```

(Shortened and wrapped to fit.) The database ends up identical in both schedules. Only the
simulated email shows that the customer was billed the old amount, which is why OrderRift
compares effects and return values as well as state.

### Visualizer

The [hosted visualizer](https://spartan2516.github.io/OrderRift/) runs the same Python engine inside
your browser. Workflows you open there are not uploaded. The first visit downloads about 15 MB, and
large explorations are slower than on your own machine. To use custom tools, run it locally.

The [release wheel](https://github.com/Spartan2516/OrderRift/releases/latest) includes the
compiled interface, so it does not need Node.js:

```bash
python -m pip install https://github.com/Spartan2516/OrderRift/releases/download/v0.1.0/orderrift-0.1.0-py3-none-any.whl
orderrift ui
```

From a source checkout, build it first with Node.js 22.12 or newer:

```bash
npm --prefix visualizer ci
npm --prefix visualizer run build
python -m pip install .
orderrift ui
```

The interface is served on `127.0.0.1` only. You can load your own JSON, step through two
schedules side by side, inspect failed assertions, and apply a suggested dependency to compare
the results before and after. OrderRift is not published on PyPI.

## Describe a workflow

A workflow lists tool calls, the state they start from, and the dependencies you have declared:

```json
{
  "schema_version": "1",
  "name": "invoice-update-send",
  "initial_state": {
    "invoices": {
      "INV-1": { "customer": "billing@acme.example", "amount_cents": 120000, "status": "draft" }
    }
  },
  "actions": [
    {
      "id": "update_invoice",
      "tool": "invoice.update",
      "args": { "invoice_id": "INV-1", "amount_cents": 135000 }
    },
    { "id": "send_invoice", "tool": "invoice.send", "args": { "invoice_id": "INV-1" } }
  ],
  "assertions": [
    { "type": "effect", "channel": "email", "where": { "amount_cents": 135000 }, "max": 1 }
  ]
}
```

Save it as `workflow.json`, then:

```bash
orderrift check workflow.json                    # explore and report
orderrift fix workflow.json -o fixed.json        # write a copy with a verified dependency
orderrift replay workflow.json --schedule send_invoice,update_invoice
```

Tools are small Python functions that read and write simulated state. OrderRift includes a few,
and you can [register your own](https://github.com/Spartan2516/OrderRift/blob/main/docs/custom-tools.md).

## Use it in CI

```bash
orderrift check workflows/*.json --json report.json
```

| Exit code | Meaning |
| ---: | --- |
| 0 | Every valid order was explored, all outcomes agree and all assertions pass |
| 1 | An order-dependent outcome or a failed assertion was found |
| 2 | Invalid workflow, tool or command |
| 3 | Nothing was found, but exploration was bounded. Pass `--allow-bounded` to accept this |

Reports contain no timestamps, so equal inputs give identical files. `orderrift schema` and
`orderrift schema --report` print JSON Schemas for both formats.

## Bundled scenarios

Each unsafe workflow has a corrected version named `<name>.fixed`. All data is synthetic.

| Scenario | What goes wrong | Orders that disagree, before | After |
| --- | --- | ---: | ---: |
| `invoice-update-send` | The customer is emailed the old amount | 3 of 6 | 0 of 3 |
| `inventory-update-report` | The report misses stock movements | 10 of 12 | 0 of 2 |
| `document-approve-publish` | Publishing is rejected and the announcement is skipped | 2 of 3 | 0 of 1 |
| `access-revoke-share` | A departing employee is given a confidential document | 2 of 3 | 0 of 2 |
| `release-pipeline` | Customers receive an outdated changelog | 184,800 of 277,200 | 0 of 92,400 |
| `independent-operations` | Nothing: safe in all 120 orders | 0 of 120 | |

"Disagree" means a different outcome from the baseline, which is the first valid order by
declaration. The `release-pipeline` row needs `--max-schedules 300000`, because the default limit
is 10,000. See the [measured results](https://github.com/Spartan2516/OrderRift/blob/main/benchmarks/RESULTS.md),
including runtimes.

## How it works

```mermaid
flowchart LR
    W[Workflow JSON] --> V[Validate<br/>schema and graph]
    V --> E[Explore<br/>valid orders]
    T[Simulated tools] --> E
    E --> C[Compare state,<br/>results, effects]
    C --> R[Isolate the race<br/>to one swap]
    R --> S[Suggest a<br/>dependency]
    S -- explore the revision --> E
    C --> O[JSON report,<br/>exit code, UI]
    R --> O
    S --> O
```

- **Exhaustive or bounded, never blurred.** OrderRift counts the valid orders exactly where that is
  feasible. If they fit within the limit it runs all of them. Otherwise it tries each unordered
  pair in both directions, then samples with a fixed seed, and reports the result as bounded.
- **Small counterexamples.** Any two disagreeing schedules are reduced to a pair that differs by
  swapping two neighboring actions. Those two actions are the race.
- **Fixes with evidence.** A suggestion is `verified` only if every order of the revised workflow
  was explored, all agree and all assertions pass. Otherwise it is `unverified` or `rejected`.

[Architecture](https://github.com/Spartan2516/OrderRift/blob/main/docs/architecture.md) explains the
algorithms and the reasoning behind them.

## What it does not do

OrderRift explores orderings of **modeled, atomic operations**. It does not prove that real tools
are safe. In particular:

- It checks your model of a tool, not the tool. If the model leaves out a side effect, OrderRift
  cannot see it.
- Each action runs to completion before the next begins. Interleavings *inside* a tool, such as
  threads, partial writes and database isolation levels, are not explored.
- The set of actions is fixed. Retries, timeouts, and agents that choose new steps based on earlier
  results are not modeled.
- A bounded run that finds nothing is not evidence that nothing is there.

The [limitations](https://github.com/Spartan2516/OrderRift/blob/main/docs/limitations.md) page has more detail.

## Documentation

- [Workflow format](https://github.com/Spartan2516/OrderRift/blob/main/docs/workflow-format.md)
- [Custom tools and the Python API](https://github.com/Spartan2516/OrderRift/blob/main/docs/custom-tools.md)
- [Architecture](https://github.com/Spartan2516/OrderRift/blob/main/docs/architecture.md)
- [Limitations](https://github.com/Spartan2516/OrderRift/blob/main/docs/limitations.md)
- [Contributing](https://github.com/Spartan2516/OrderRift/blob/main/CONTRIBUTING.md) and
  [security policy](https://github.com/Spartan2516/OrderRift/blob/main/SECURITY.md)

## License

[MIT](https://github.com/Spartan2516/OrderRift/blob/main/LICENSE)
