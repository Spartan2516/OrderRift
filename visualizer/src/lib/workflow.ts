import type { Action, Dependency, Json, Workflow } from "../types";

/** Return a copy of the workflow with extra dependencies. The input is not modified. */
export function addDependencies(workflow: Workflow, added: Dependency[]): Workflow {
  return {
    ...workflow,
    actions: workflow.actions.map((action) => {
      const before = added.filter((d) => d.after === action.id).map((d) => d.before);
      return before.length === 0
        ? action
        : { ...action, depends_on: [...new Set([...(action.depends_on ?? []), ...before])] };
    }),
  };
}

/** A topological order that always picks the first (or last) ready action as declared. */
export function topologicalOrder(actions: Action[], pick: "first" | "last"): string[] {
  const done = new Set<string>();
  while (done.size < actions.length) {
    const ready = actions.filter(
      (a) => !done.has(a.id) && (a.depends_on ?? []).every((d) => done.has(d)),
    );
    const next = pick === "first" ? ready[0] : ready.at(-1);
    if (!next) throw new Error("the workflow has a dependency cycle");
    done.add(next.id);
  }
  return [...done];
}

/** Flatten JSON into `[pointer, value]` leaves. Empty containers are kept as leaves. */
export function leaves(value: Json, path = ""): [string, Json][] {
  if (value !== null && typeof value === "object") {
    const entries: [string, Json][] = Array.isArray(value)
      ? value.map((v, i) => [String(i), v])
      : Object.entries(value);
    if (entries.length > 0) {
      return entries.flatMap(([key, child]) =>
        leaves(child, `${path}/${key.replaceAll("~", "~0").replaceAll("/", "~1")}`),
      );
    }
  }
  return [[path || "/", value]];
}

export interface StateRow {
  path: string;
  a: Json | undefined;
  b: Json | undefined;
  differs: boolean;
}

/** Line up two states by path. A side that lacks the path is undefined. */
export function stateRows(a: Json, b: Json): StateRow[] {
  const left = new Map(leaves(a));
  const right = new Map(leaves(b));
  return [...new Set([...left.keys(), ...right.keys()])].sort().map((path) => {
    const x = left.get(path);
    const y = right.get(path);
    return { path, a: x, b: y, differs: JSON.stringify(x) !== JSON.stringify(y) };
  });
}

export function show(value: Json | undefined): string {
  return value === undefined ? "not set" : JSON.stringify(value);
}

/** Exact up to the safe integer range, approximate beyond it. */
export function formatCount(value: number | null): string {
  if (value === null) return "an unknown number of";
  return value <= Number.MAX_SAFE_INTEGER
    ? value.toLocaleString("en-US")
    : `about ${value.toExponential(1).replace("e+", " × 10^")}`;
}
