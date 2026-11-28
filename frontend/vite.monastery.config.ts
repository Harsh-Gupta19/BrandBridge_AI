/// <reference types="vitest" />

// Monastery: a standalone, read-only viewer of the committed monastery_snapshot_v*.json files
// (D161, D178, D179). No backend, no Drive. Run `npm run monastery`, open
// http://localhost:5174/monastery.html. Kept separate from the app's vite.config.ts.

import path from "node:path";

import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const repoRoot = path.resolve(__dirname, "..");

export default defineConfig({
  plugins: [react()],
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
    open: "/monastery.html",
    // The snapshots live in docs/ml/content-understanding, outside the frontend folder.
    fs: { allow: [repoRoot] },
  },
  preview: { port: 5174 },
});
