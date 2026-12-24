import { describe, expect, it } from "vitest";
import type { Action, Workflow } from "../types";
import { layoutGraph } from "./layout";
import { addDependencies, formatCount, leaves, stateRows, topologicalOrder } from "./workflow";

const action = (id: string, ...depends_on: string[]): Action => ({ id, tool: "t", depends_on });
const diamond = [action("d", "b", "c"), action("b", "a"), action("c", "a"), action("a")];

describe("addDependencies", () => {
  it("adds edges without duplicating or mutating", () => {
    const workflow: Workflow = { name: "w", actions: [action("a"), action("b", "a"), action("c")] };
    const next = addDependencies(workflow, [
      { before: "a", after: "b" },
      { before: "a", after: "c" },
      { before: "b", after: "c" },
    ]);
    expect(next.actions.map((a) => a.depends_on)).toEqual([[], ["a"], ["a", "b"]]);
    expect(workflow.actions[2]?.depends_on).toEqual([]);
  });
});

describe("topologicalOrder", () => {
  it("respects dependencies regardless of declaration order", () => {
    expect(topologicalOrder(diamond, "first")).toEqual(["a", "b", "c", "d"]);
    expect(topologicalOrder(diamond, "last")).toEqual(["a", "c", "b", "d"]);
  });

  it("rejects cycles instead of looping", () => {
    expect(() => topologicalOrder([action("x", "y"), action("y", "x")], "first")).toThrow("cycle");
  });
});

describe("state rows", () => {
  it("flattens nested values, keeps empty containers and escapes keys", () => {
    expect(leaves({ a: { "b/c": [1, null] }, e: {} })).toEqual([
      ["/a/b~1c/0", 1],
      ["/a/b~1c/1", null],
      ["/e", {}],
    ]);
  });

  it("marks changed and one-sided paths", () => {
    const rows = stateRows({ x: 1, y: 2 }, { x: 1, y: 3, z: null });
    expect(rows.map((r) => [r.path, r.differs])).toEqual([
      ["/x", false],
      ["/y", true],
      ["/z", true],
    ]);
  });
});

describe("layoutGraph", () => {
  it("places every node after its dependencies without overlap", () => {
    const { nodes, edges } = layoutGraph(diamond);
    for (const { from, to } of edges) {
      expect(nodes.get(from)!.x).toBeLessThan(nodes.get(to)!.x);
    }
    const spots = new Set([...nodes.values()].map((n) => `${n.x},${n.y}`));
    expect(spots.size).toBe(4);
  });
});

it("formats counts that exceed the safe integer range as approximate", () => {
  expect(formatCount(277200)).toBe("277,200");
  expect(formatCount(2.65e32)).toBe("about 2.6 × 10^32");
  expect(formatCount(null)).toBe("an unknown number of");
});
