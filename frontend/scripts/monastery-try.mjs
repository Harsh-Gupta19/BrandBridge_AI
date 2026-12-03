/* global process, console, setTimeout -- a Node script, not browser code */
// `npm run monastery:try`: the local "Try a caption" server (127.0.0.1:8790, the production content
// runtime v1.1: backend/scripts/monastery_caption) and the Monastery viewer in dev mode, together.
// Ctrl+C stops both. Node built-ins only (D197).
//
// Python: MONASTERY_PYTHON, else backend/.venv/bin/python. The server reads the v1.1 bundles and the pinned
// e5 from CONTENT_SHADOW_BUNDLES_DIR / CONTENT_SHADOW_ENCODER_DIR (defaults: data/content_understanding/
// bundles_v1_1 and .local/output_01/runtime/AC/encoder_*); see docs/monastery/MONASTERY_HANDOFF.md.
import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const backend = path.resolve(frontend, "../backend");
const python = process.env.MONASTERY_PYTHON || path.join(backend, ".venv/bin/python");
if (!existsSync(python)) {
  console.error(
    `No Python at ${python}. Create backend/.venv (pip install -r requirements-worker.txt) or set MONASTERY_PYTHON.`,
  );
  process.exit(1);
}

// MONASTERY_TRY_PORT: the caption server's port (default 8790); the viewer's dev proxy reads the same.
const port = process.env.MONASTERY_TRY_PORT || "8790";

const children = [
  spawn(python, ["-m", "scripts.monastery_caption.server", "--port", port], {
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
