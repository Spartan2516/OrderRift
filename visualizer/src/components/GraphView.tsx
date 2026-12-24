import { useMemo } from "react";
import { layoutGraph, NODE, type PlacedNode } from "../lib/layout";
import type { Action, Dependency } from "../types";

interface Props {
  actions: Action[];
  race: [string, string] | null;
  added: Dependency[];
  currentA: string | undefined;
  currentB: string | undefined;
}

const midY = (n: PlacedNode) => n.y + NODE.height / 2;

function edgePath(from: PlacedNode, to: PlacedNode): string {
  const x1 = from.x + NODE.width;
  const x2 = to.x - 7;
  const bend = Math.max(24, (x2 - x1) / 2);
  return `M${x1},${midY(from)} C${x1 + bend},${midY(from)} ${x2 - bend},${midY(to)} ${x2},${midY(to)}`;
}

function racePath(p: PlacedNode, q: PlacedNode): string {
  if (p.x === q.x) {
    const [top, bottom] = p.y < q.y ? [p, q] : [q, p];
    const x = top.x + NODE.width / 2;
    // Neighbors get a short link. Otherwise curve around the nodes in between.
    if (bottom.y - top.y <= NODE.height + NODE.gapY) {
      return `M${x},${top.y + NODE.height} L${x},${bottom.y}`;
    }
    const side = top.x + NODE.width;
    return `M${side},${midY(top)} C${side + 44},${midY(top)} ${side + 44},${midY(bottom)} ${side},${midY(bottom)}`;
  }
  const [left, right] = p.x < q.x ? [p, q] : [q, p];
  return `M${left.x + NODE.width},${midY(left)} L${right.x},${midY(right)}`;
}

export function GraphView({ actions, race, added, currentA, currentB }: Props) {
  const layout = useMemo(() => layoutGraph(actions), [actions]);
  const isAdded = (from: string, to: string) =>
    added.some((d) => d.before === from && d.after === to);
  const racing = race?.map((id) => layout.nodes.get(id));

  return (
    <div className="graph-scroll">
      <svg
        className="graph"
        width={layout.width}
        height={layout.height}
        viewBox={`0 0 ${layout.width} ${layout.height}`}
        role="img"
        aria-label={`Dependency graph with ${actions.length} actions and ${layout.edges.length} dependencies`}
      >
        <defs>
          {["edge", "added"].map((kind) => (
            <marker
              key={kind}
              id={`arrow-${kind}`}
              className={`arrow ${kind}`}
              viewBox="0 0 8 8"
              refX="1"
              refY="4"
              markerWidth="8"
              markerHeight="8"
              markerUnits="userSpaceOnUse"
              orient="auto"
            >
              <path d="M0,0 L8,4 L0,8 z" />
            </marker>
          ))}
        </defs>
        {layout.edges.map(({ from, to }) => {
          const kind = isAdded(from, to) ? "added" : "edge";
          return (
            <path
              key={`${from}>${to}`}
              className={`link ${kind}`}
              d={edgePath(layout.nodes.get(from)!, layout.nodes.get(to)!)}
              markerEnd={`url(#arrow-${kind})`}
            />
          );
        })}
        {racing?.[0] && racing[1] && (
          <path className="link race" d={racePath(racing[0], racing[1])} />
        )}
        {[...layout.nodes.values()].map((node) => (
          <g
            key={node.id}
            className={`node${race?.includes(node.id) ? " racing" : ""}`}
            transform={`translate(${node.x},${node.y})`}
          >
            <title>{`${node.id} (${node.tool})`}</title>
            <rect width={NODE.width} height={NODE.height} rx="6" />
            <text x="12" y="19" className="node-id">
              {node.id.length > 20 ? `${node.id.slice(0, 19)}…` : node.id}
            </text>
            <text x="12" y="35" className="node-tool">
              {node.tool.length > 24 ? `${node.tool.slice(0, 23)}…` : node.tool}
            </text>
            {[
              { label: "A", on: currentA === node.id, x: NODE.width - 30 },
              { label: "B", on: currentB === node.id, x: NODE.width - 10 },
            ].map(
              ({ label, on, x }) =>
                on && (
                  <g key={label} className={`tag tag-${label.toLowerCase()}`}>
                    <circle cx={x} cy="0" r="9" />
                    <text x={x} y="4" textAnchor="middle">
                      {label}
                    </text>
                  </g>
                ),
            )}
          </g>
        ))}
      </svg>
    </div>
  );
}
