import type { Action } from "../types";

export const NODE = { width: 172, height: 46, gapX: 64, gapY: 22, margin: 14 };

export interface PlacedNode {
  id: string;
  tool: string;
  x: number;
  y: number;
}

export interface Layout {
  nodes: Map<string, PlacedNode>;
  edges: { from: string; to: string }[];
  width: number;
  height: number;
}

/**
 * Left-to-right layered layout. A node's column is its longest dependency chain, and rows are
 * ordered by the average row of their dependencies to reduce crossings.
 */
export function layoutGraph(actions: Action[]): Layout {
  const byId = new Map(actions.map((a) => [a.id, a]));
  const depth = new Map<string, number>();
  const depthOf = (id: string): number => {
    const known = depth.get(id);
    if (known !== undefined) return known;
    const parents = (byId.get(id)?.depends_on ?? []).map(depthOf);
    const value = parents.length === 0 ? 0 : Math.max(...parents) + 1;
    depth.set(id, value);
    return value;
  };

  const columns: Action[][] = [];
  for (const action of actions) (columns[depthOf(action.id)] ??= []).push(action);

  const row = new Map<string, number>();
  for (const column of columns) {
    const weight = (a: Action, i: number) => {
      const parents = a.depends_on ?? [];
      return parents.length === 0
        ? i
        : parents.reduce((sum, p) => sum + (row.get(p) ?? 0), 0) / parents.length;
    };
    column
      .map((action, i) => ({ action, key: weight(action, i) }))
      .sort((p, q) => p.key - q.key)
      .forEach(({ action }, i) => row.set(action.id, i));
  }

  const nodes = new Map<string, PlacedNode>();
  for (const { id, tool } of actions) {
    nodes.set(id, {
      id,
      tool,
      x: NODE.margin + depthOf(id) * (NODE.width + NODE.gapX),
      y: NODE.margin + (row.get(id) ?? 0) * (NODE.height + NODE.gapY),
    });
  }
  const tallest = Math.max(...columns.map((c) => c.length));
  return {
    nodes,
    edges: actions.flatMap((a) => (a.depends_on ?? []).map((from) => ({ from, to: a.id }))),
    width: 2 * NODE.margin + columns.length * (NODE.width + NODE.gapX) - NODE.gapX,
    height: 2 * NODE.margin + tallest * (NODE.height + NODE.gapY) - NODE.gapY,
  };
}
