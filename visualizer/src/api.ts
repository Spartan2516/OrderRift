import type { Comparison, Info, Report, Workflow } from "./types";

export class ApiError extends Error {
  constructor(readonly problems: string[]) {
    super(problems.join("; "));
  }
}

async function call<T>(path: string, body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(
      path,
      body === undefined
        ? undefined
        : {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body),
          },
    );
  } catch {
    throw new ApiError(["The OrderRift server is not reachable. Is `orderrift ui` still running?"]);
  }
  const data: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const problems = (data as { problems?: string[] } | null)?.problems;
    throw new ApiError(problems ?? [`Request failed with status ${response.status}`]);
  }
  return data as T;
}

export const fetchInfo = () => call<Info>("/api/info");

export const analyze = (workflow: Workflow, maxSchedules: number, seed: number) =>
  call<Report>("/api/analyze", { workflow, max_schedules: maxSchedules, seed });

export const compare = (workflow: Workflow, a: string[], b: string[]) =>
  call<Comparison>("/api/compare", { workflow, a, b });
