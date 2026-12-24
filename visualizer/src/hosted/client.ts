import { ApiError } from "../errors";
import type { Request, Response } from "./worker";

interface Pending {
  resolve: (answer: string) => void;
  reject: (error: ApiError) => void;
}

let worker: Worker | null = null;
let lastId = 0;
const pending = new Map<number, Pending>();

/** A failed engine may be in any state, so drop it. The next request starts a fresh one. */
function abandon(reason: string) {
  console.error(reason);
  worker?.terminate();
  worker = null;
  const error = new ApiError([
    "The Python engine did not load, or stopped during this request. Try again or reload the page.",
  ]);
  for (const { reject } of pending.values()) reject(error);
  pending.clear();
}

function engine(): Worker {
  if (worker) return worker;
  worker = new Worker(new URL("./worker.ts", import.meta.url), { type: "module" });
  worker.onerror = (event) => abandon(event.message || "the worker did not load");
  worker.onmessage = ({ data }: MessageEvent<Response>) => {
    if ("failure" in data) {
      abandon(data.failure);
      return;
    }
    pending.get(data.id)?.resolve(data.answer);
    pending.delete(data.id);
  };
  return worker;
}

/** Same contract as an HTTP call to the local server: JSON in, a value or problems out. */
export async function call<T>(name: string, body?: unknown): Promise<T> {
  const answer = await new Promise<string>((resolve, reject) => {
    const id = ++lastId;
    pending.set(id, { resolve, reject });
    engine().postMessage({ id, name, body: JSON.stringify(body ?? null) } satisfies Request);
  });
  const result = JSON.parse(answer) as { value: T } | { problems: string[] };
  if ("problems" in result) throw new ApiError(result.problems);
  return result.value;
}
