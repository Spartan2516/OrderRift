// Mirrors the JSON produced by the Python engine (see `orderrift schema --report`).

export type Json = null | boolean | number | string | Json[] | { [key: string]: Json };

export interface Action {
  id: string;
  tool: string;
  args?: Record<string, Json>;
  depends_on?: string[];
  description?: string;
}

export interface Workflow {
  name: string;
  title?: string;
  description?: string;
  actions: Action[];
  [key: string]: unknown;
}

export interface Example extends Workflow {
  id: string;
}

export interface Info {
  version: string;
  tools: { name: string; description: string }[];
  examples: Example[];
}

export interface Stats {
  exhaustive: boolean;
  explored: number;
  total_orders: number | null;
  max_schedules: number;
  seed: number;
  sampling: "enumeration" | "uniform" | "ready-choice";
  unordered_pairs: number;
  pairs_seen_both_ways: number;
}

export interface Access {
  path: string;
  exists: boolean;
  value: Json;
}

export interface Effect {
  channel: string;
  stream: string;
  payload: Json;
  action: string;
}

export interface Step {
  action: string;
  tool: string;
  status: "ok" | "failed" | "skipped";
  result: Json;
  error: string | null;
  reads: Access[];
  writes: Access[];
  effects: Effect[];
  state_after: Json;
}

export interface Trace {
  schedule: string[];
  steps: Step[];
  final_state: Json;
  effects: Effect[];
}

export interface Difference {
  aspect: "state" | "status" | "result" | "effect" | "read";
  location: string;
  action: string | null;
  a: Json;
  b: Json;
  missing_in: "a" | "b" | null;
}

export interface Divergence {
  after_steps: number;
  difference: Difference;
  explanation: string;
}

export interface Comparison {
  a: Trace;
  b: Trace;
  differences: Difference[];
  first_divergence: Divergence | null;
}

export interface Dependency {
  before: string;
  after: string;
}

export interface Suggestion {
  status: "verified" | "unverified" | "rejected";
  add_dependencies: Dependency[];
  reason: string;
  checked_against_assertions: boolean;
  exploration: Stats;
  failed_assertions: number[];
}

export type Verdict = "consistent" | "order_dependent" | "assertion_failure" | "inconclusive";

export interface Report {
  workflow: { name: string; title: string; digest: string };
  verdict: Verdict;
  summary: string;
  exploration: Stats;
  distinct_outcomes: number;
  inconsistent_schedules: number;
  outcomes: { id: string; schedules: number; example_schedule: string[] }[];
  assertions: {
    index: number;
    type: string;
    description: string;
    passed_schedules: number;
    failed_schedules: number;
    failures: { outcome: string; schedule: string[]; detail: string }[];
  }[];
  counterexample: (Comparison & { racing_actions: [string, string] }) | null;
  suggestions: Suggestion[];
  suggestion_note: string;
}
