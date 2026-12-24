# Limitations

## It checks a model

OrderRift runs simulated tools, never real ones. A `consistent` verdict means that the *modeled*
operations gave one outcome in every valid order. It says nothing about side effects the model
leaves out, or about places where the real tool behaves differently.

## Actions are atomic

One action finishes before the next starts. OrderRift does not explore interleavings inside a tool,
including threads, async tasks, partial writes, lock contention and database isolation levels. If a
real tool has a gap between reading and writing, model it as separate actions.

## The workflow is fixed

Every schedule runs the same actions with the same declared dependencies. Not modeled:

- agents that decide on further steps from earlier results
- retries, timeouts, duplicate delivery and crashes partway through a workflow
- time, including rate limits and expiry

## Exploration can be bounded

The number of valid orders grows factorially with parallel actions. Beyond the limit, OrderRift
samples. A bounded run can find a race, but it cannot rule one out, which is why it reports
`inconclusive` and exits with code 3.

- Pair probes run each unordered pair in one early context. A race that needs a third action to run
  first may need sampling to find it.
- For very wide graphs the total is not computed, and sampling is not uniform.
- Bounded results depend on the seed and the limit. Both are in the report.

## Suggestions only add dependencies

OrderRift does not suggest splitting a tool, adding a lock or changing arguments. The search is
breadth-first with a limit of 32 candidates, so it may not find a fix that needs many dependencies,
or the least restrictive one. A verified fix is verified for that exact workflow and initial state,
not for other inputs.

Adding a dependency also makes the later action conditional: it is skipped if the earlier one
fails.

## Assertions define intent

Without assertions OrderRift can tell that outcomes disagree, but not which one is right.
