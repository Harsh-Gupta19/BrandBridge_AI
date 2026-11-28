/* global process, console, setTimeout -- a Node script, not browser code */
// `npm run monastery:try`: the local "Try a caption" server (127.0.0.1:8790, bundles_v1) and the
// Monastery viewer in dev mode, together. Ctrl+C stops both. Node built-ins only (D197).
import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const backend = path.resolve(frontend, "../backend");
const python = path.join(backend, ".venv/bin/python");
if (!existsSync(python)) {
  console.error(`No backend virtualenv at ${python}. Create it first (see backend/README).`);
  process.exit(1);
}

const children = [
  spawn(python, ["-m", "app.ml.training.content_understanding.bundles.server"], {
    cwd: backend,
    stdio: "inherit",
  }),
  spawn("npx", ["vite", "--config", "vite.monastery.config.ts"], {
    cwd: frontend,
    stdio: "inherit",
  }),
];

let stopping = false;
const stop = (code = 0) => {
  if (stopping) return;
  stopping = true;
  for (const c of children) if (c.exitCode === null) c.kill("SIGTERM");
  setTimeout(() => process.exit(code), 500);
};
for (const c of children) c.on("exit", (code) => stop(code ?? 0));
process.on("SIGINT", () => stop(0));
process.on("SIGTERM", () => stop(0));
