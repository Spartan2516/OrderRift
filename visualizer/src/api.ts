import { ApiError } from "./errors";
import type { Comparison, Info, Report, Workflow } from "./types";

export { ApiError };

/** True in the static site, where the Python engine runs in the browser instead of a server. */
export const HOSTED = import.meta.env.MODE === "hosted";

async function call<T>(name: string, body?: unknown): Promise<T> {
  if (HOSTED) return (await import("./hosted/client")).call<T>(name, body);
  let response: Response;
  try {
    response = await fetch(
      `/api/${name}`,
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

export const fetchInfo = () => call<Info>("info");

export const analyze = (workflow: Workflow, maxSchedules: number, seed: number) =>
  call<Report>("analyze", { workflow, max_schedules: maxSchedules, seed });

export const compare = (workflow: Workflow, a: string[], b: string[]) =>
  call<Comparison>("compare", { workflow, a, b });
