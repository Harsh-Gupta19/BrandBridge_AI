/// <reference types="vitest" />

// Monastery: a standalone, read-only viewer of the committed monastery_snapshot_v*.json files
// (D161, D178, D179). No backend, no Drive. Run `npm run monastery`, open
// http://localhost:5174/monastery.html. Kept separate from the app's vite.config.ts.

import fs from "node:fs";
import path from "node:path";

import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vite";

const repoRoot = path.resolve(__dirname, "..");

// The real-caption examples pack (D186) is local only: git-ignored, and served by the DEV server
// alone, at a fixed path, from the private data folder. A build never contains it: this route
// does not exist outside `npm run monastery`, and the viewer only asks for it in dev mode
// (same path in src/features/monastery/data/privatePack.ts).
// The "Try a campaign" pack (design brief §5) follows the same rule: real names and captions, written
// by backend/scripts/monastery_try_pack.py into the git-ignored .local folder (same path in
// src/features/monastery/data/tryCampaign.ts).
const PRIVATE_PACKS: Record<string, string> = {
  "/__monastery_private/examples_pack_v1.json": path.join(
    repoRoot,
    "data/content_understanding/monastery_private/examples_pack_v1.json",
  ),
  "/__monastery_private/try_pack_v1.json": path.join(
    repoRoot,
    ".local/evidence/matching_v3/monastery/try_pack_v1.json",
  ),
};

function privatePackDevOnly(): Plugin {
  return {
    name: "monastery-private-pack-dev-only",
    apply: "serve",
    configureServer(server) {
      for (const [route, file] of Object.entries(PRIVATE_PACKS)) {
        server.middlewares.use(route, (_req, res) => {
          if (!fs.existsSync(file)) {
            res.statusCode = 404;
            res.end();
            return;
          }
          res.setHeader("Content-Type", "application/json; charset=utf-8");
          res.setHeader("Cache-Control", "no-store");
          fs.createReadStream(file).pipe(res);
        });
      }
    },
  };
}

export default defineConfig({
  plugins: [react(), privatePackDevOnly()],
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "./src"),
    },
  },
  css: {
    preprocessorOptions: {
      scss: {
        api: "modern-compiler",
        additionalData: `@reference "${path.resolve(__dirname, "src/styles.css")}";\n`,
      },
    },
  },
  build: {
    outDir: "dist/monastery",
    emptyOutDir: true,
    rollupOptions: { input: path.resolve(__dirname, "monastery.html") },
    // Each snapshot is one JSON chunk (data, loaded one version at a time) of ~0.5 MB; the viewer
    // is a local, read-only tool, so the 500 kB default warning does not apply here.
    chunkSizeWarningLimit: 1024,
  },
  server: {
    port: 5174,
    // "Try a caption" (D197): the dev server forwards to the local bundles server on 127.0.0.1;
    // a build has no proxy and no Try view.
    proxy: {
      "/__monastery_try": {
        // MONASTERY_TRY_PORT: the server's port when 8790 is taken (npm run monastery:try passes it on).
        target: `http://127.0.0.1:${process.env.MONASTERY_TRY_PORT || 8790}`,
        changeOrigin: false,
        rewrite: (p) => p.replace(/^\/__monastery_try/, ""),
      },
    },
    open: "/monastery.html",
    // The snapshots live in docs/ml/content-understanding, outside the frontend folder.
    fs: { allow: [repoRoot] },
  },
  preview: { port: 5174 },
});
