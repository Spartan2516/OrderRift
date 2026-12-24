// Runs the unmodified Python engine in a web worker, so the page stays responsive meanwhile.
import type { PyodideAPI } from "pyodide";

export interface Request {
  id: number;
  name: string;
  body: string;
}
export type Response = { id: number } & ({ answer: string } | { failure: string });

declare const __RUNTIME_DIR__: string;

// The engine is compiled into this file from the same commit. The CLI and HTTP server are not used.
const sources = import.meta.glob<string>(
  [
    "../../../src/orderrift/*.py",
    "../../../src/orderrift/scenarios/*.json",
    "!../../../src/orderrift/{__main__,cli,server}.py",
  ],
  { query: "?raw", import: "default", eager: true },
);

const BRIDGE = `
import json, sys
sys.path.insert(0, "/engine")
from orderrift import builtin_registry
from orderrift.api import Api, RequestError

_api = Api(builtin_registry())

def answer(name, body):
    try:
        value = _api.info() if name == "info" else _api.post(name, body)
    except RequestError as exc:
        return json.dumps({"problems": list(exc.problems)})
    return json.dumps({"value": value})

answer
`;

async function start(): Promise<(name: string, body: string) => string> {
  // This file is in assets/. The runtime is next to index.html, one level up.
  const indexURL = new URL(`../${__RUNTIME_DIR__}`, self.location.href).href;
  const { loadPyodide } = (await import(/* @vite-ignore */ `${indexURL}pyodide.mjs`)) as {
    loadPyodide: (options: object) => Promise<PyodideAPI>;
  };
  const python = await loadPyodide({ indexURL, packages: ["pydantic"] });
  python.FS.mkdirTree("/engine/orderrift/scenarios");
  for (const [path, text] of Object.entries(sources)) {
    python.FS.writeFile(`/engine/${path.slice(path.indexOf("orderrift/"))}`, text);
  }
  return python.runPython(BRIDGE);
}

const ready = start();

self.onmessage = async ({ data: { id, name, body } }: MessageEvent<Request>) => {
  let response: Response;
  try {
    response = { id, answer: (await ready)(name, body) };
  } catch (error) {
    response = { id, failure: String(error) };
  }
  self.postMessage(response);
};
