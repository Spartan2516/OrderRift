# Architecture

OrderRift is a Python engine with two front ends, a CLI and a web interface. Both call the same
`analyze()` function, so they cannot disagree.

```mermaid
flowchart TB
    subgraph frontends [Front ends]
        CLI[cli.py]
        UI[visualizer<br/>React + TypeScript]
        SRV[server.py<br/>loopback HTTP]
        WRK[worker.ts<br/>Python in the browser]
        API[api.py<br/>requests]
        UI <-- local --> SRV
        UI <-- hosted --> WRK
        SRV --> API
        WRK --> API
    end
    subgraph engine [Engine]
        REP[report.py<br/>analysis pipeline]
        FIX[repair.py<br/>dependency search]
        EXP[explore.py<br/>schedules, outcomes, races]
        CMP[compare.py<br/>outcomes, first divergence]
        AST[assertions.py]
        SIM[engine.py<br/>atomic execution]
        GRA[graph.py<br/>DAG, counting, sampling]
        STA[state.py<br/>persistent state]
        TOO[tools.py<br/>registry, context]
    end
    MOD[models.py<br/>workflow document]
    CLI --> REP
    API --> REP
    REP --> EXP
    REP --> CMP
    REP --> FIX
    FIX --> EXP
    EXP --> AST
    EXP --> CMP
    EXP --> SIM
    SIM --> GRA
    SIM --> TOO
    TOO --> STA
    GRA --> MOD
```

## Execution

`Simulator.execute` runs one schedule. For each action, a tool receives a `ToolContext` with `read`,
`write`, `delete` and `emit`. Actions are atomic:

- On success, the new state and effects are kept.
- On `ToolError`, the writes and effects are dropped and the failure becomes part of the outcome.
  Actions that depend on a failed action are skipped.
- Any other exception is a bug in the tool model. It aborts the analysis instead of being recorded
  as an outcome.

Values are copied on the way in and out, so a tool cannot hold a reference to state and change it
later.

### Checkpoint reuse

State is a persistent tree. A write copies only the containers along its path and leaves the old
root untouched, so every step's root is a free checkpoint. When the next schedule shares a prefix
with the previous one, execution resumes from the checkpoint at the end of that prefix. Schedules
are enumerated in lexicographic order, which keeps shared prefixes long: 8 independent actions take
109,600 action runs instead of 322,560.

A property-based test checks that this shortcut gives exactly the same trace as a run from scratch.

## Exploration

A schedule is a linear extension of the dependency DAG. Sets of finished actions are integer
bitmasks.

```mermaid
flowchart TD
    A[Count valid orders<br/>by dynamic programming] --> B{Count known?}
    B -- yes --> C{Within the limit?}
    B -- "no, too wide" --> D[Enumerate one order<br/>past the limit]
    C -- yes --> X[Run every order<br/>exhaustive]
    C -- no --> P
    D -- ran out first --> X
    D -- reached it --> P[Run each unordered pair<br/>back to back, both ways]
    P --> S[Add seeded random orders<br/>up to the limit]
    S --> Y[bounded]
```

**Counting.** The number of ways to finish from a set of completed actions is the sum over each
ready action of the ways to finish after it. The work grows with the number of reachable sets, not
the number of orders, but it is still exponential in the width of the graph. After 100,000 sets the
counter gives up and the total is reported as unknown.

**Sampling.** With the counts available, choosing each next action in proportion to its completions
makes every valid order equally likely. Picking uniformly among ready actions, which is the simpler
approach, does not. Without counts OrderRift falls back to that approach and says so: the report's
`sampling` field reads `ready-choice` instead of `uniform`.

**Pair probes.** Random orders can miss a rare race. Before sampling, each pair of actions with no
dependency path between them is run back to back in both directions, as early as possible. If a
race shows up in that context, a bounded run finds it whatever the seed, as long as the limit allows
for all the probes. `pairs_seen_both_ways` shows how many pairs were observed in both orders.

## Outcomes

An outcome is the combination of:

1. final state, minus any paths the workflow explicitly ignores
2. the status, return value and error of every action
3. simulated effects, in order within each `(channel, stream)` pair by default
4. which assertions passed

It is serialized as canonical JSON and hashed. Schedules with equal hashes form one outcome class.

Comparing effects per stream is a deliberate default. Two emails to different people may be sent in
either order without anyone noticing. Two emails to the same person may not. `effect_order` can
make this stricter or looser.

This comparison is semantic. Two increments to one counter touch the same state, but every order
gives the same result, so they are not reported.

## Isolating a race

Two schedules from different outcome classes may differ in many places. OrderRift walks from one to
the other by swapping adjacent actions, in the style of bubble sort. Only pairs that the two ends
order differently are swapped, so no dependency is ever violated and each intermediate order is
valid. The ends have different outcomes, so the outcome must change at some step along the way.
That step gives two schedules that are identical apart from two neighboring actions.

**First divergence.** The two actions are always in different positions, which is not interesting in
itself. OrderRift walks both runs together. It compares an action once both runs have executed it,
and compares state and effects whenever both runs have executed the same set of actions. The first
mismatch is reported, along with the input that caused it if the action read something different.

## Suggesting dependencies

The race `(x, y)` gives two candidates: `y` waits for `x`, or `x` waits for `y`. OrderRift explores
the workflow with each one added. If a candidate still diverges, its next race is isolated and
branched on in the same way. This is a breadth-first search, so it prefers fewer added
dependencies. It stops after 32 candidates.

| Status | Requirement |
| --- | --- |
| `verified` | The revision was explored exhaustively, has one outcome, and passes all assertions |
| `unverified` | No problem was found, but the revision was explored within a limit |
| `rejected` | Every explored order gives one outcome, but it fails an assertion |

Without assertions OrderRift cannot tell which direction is intended. Both may be verified as
consistent, and the report says that you need to choose.

## Visualizer

![The visualizer showing the invoice workflow, its race, failed assertion, suggested dependencies and two schedules side by side](images/visualizer.png)

The interface contains no analysis logic. It sends workflow JSON to `api.py` and draws the results.
There are two ways to reach it.

**Local.** `orderrift ui` answers `/api/analyze` and `/api/compare`. The server uses the Python standard library, listens on
`127.0.0.1`, checks the `Host` and `Origin` headers, limits request size, and only serves files that
were in the package when it started.

**Hosted.** The [public site](https://spartan2516.github.io/OrderRift/) is a set of static files with no
server behind it. [Pyodide](https://pyodide.org), which is CPython compiled to WebAssembly, runs the
same Python files in a web worker. The build copies Pyodide and Pydantic into the site and checks
their hashes, so the page requests nothing from other domains. A browser test compares its reports for
every bundled example with those of the regular engine.
