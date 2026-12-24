import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import runtimePackage from "pyodide/package.json" with { type: "json" };
import type { Plugin } from "vite";

/** The engine's only runtime dependency. Its own dependencies are resolved from the lock file. */
const REQUIRED = ["pydantic"];
const RUNTIME_FILES = [
  "pyodide.mjs",
  "pyodide.asm.mjs",
  "pyodide.asm.wasm",
  "python_stdlib.zip",
  "pyodide-lock.json",
];

interface Lock {
  packages: Record<string, { file_name: string; sha256: string; depends: string[] }>;
}

/** Versioned, so a cached page never mixes files from two Pyodide releases. */
export const RUNTIME_DIR = `pyodide-${runtimePackage.version}/`;

const normalize = (name: string) => name.toLowerCase().replaceAll("_", "-");

async function download(file: string, sha256: string): Promise<Uint8Array> {
  const url = `https://cdn.jsdelivr.net/pyodide/v${runtimePackage.version}/full/${file}`;
  const response = await fetch(url);
  if (!response.ok) throw new Error(`${url} answered ${response.status}`);
  const bytes = new Uint8Array(await response.arrayBuffer());
  const actual = createHash("sha256").update(bytes).digest("hex");
  if (actual !== sha256) throw new Error(`${file} does not match the checksum in the lock file`);
  return bytes;
}

/**
 * Puts Python and Pydantic next to the page, so visitors load nothing from another site.
 *
 * The runtime comes from the npm package, which package-lock.json pins by hash. The wheels are not
 * in that package, so they are downloaded here and checked against the lock file inside it.
 */
export function pyodideRuntime(): Plugin {
  return {
    name: "orderrift:pyodide-runtime",
    async generateBundle() {
      const read = (file: string) =>
        readFile(new URL(`node_modules/pyodide/${file}`, import.meta.url));
      for (const file of RUNTIME_FILES) {
        this.emitFile({ type: "asset", fileName: RUNTIME_DIR + file, source: await read(file) });
      }
      this.emitFile({
        type: "asset",
        fileName: `${RUNTIME_DIR}LICENSES.md`,
        source: await readFile(new URL("hosted-licenses.md", import.meta.url)),
      });
      const { packages } = JSON.parse((await read("pyodide-lock.json")).toString()) as Lock;
      const wanted = new Set(REQUIRED);
      for (const name of wanted) {
        const entry = packages[name];
        if (!entry) throw new Error(`Pyodide has no package named ${name}`);
        // Names added to a set during iteration are visited too.
        entry.depends.forEach((d) => wanted.add(normalize(d)));
        this.emitFile({
          type: "asset",
          fileName: RUNTIME_DIR + entry.file_name,
          source: await download(entry.file_name, entry.sha256),
        });
      }
    },
  };
}
