/// <reference types="vitest" />

import path from "node:path";

import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv } from "vite";

export default defineConfig(({ mode }) => {
  // Mode-specific .env files and deployment environment variables select the API host.
  const environment = loadEnv(mode, __dirname, "VITE_");
  const apiBaseUrl = (
    environment.VITE_API_BASE_URL ??
    (mode === "development" || mode === "test" ? "http://localhost:8000" : "")
  )
    .trim()
    .replace(/\/+$/, "");
  const apiPrefix = `/${(environment.VITE_API_PREFIX ?? "/api/v1").replace(/^\/+|\/+$/g, "")}`;

  return {
    envDir: __dirname,
    define: {
      "import.meta.env.VITE_API_BASE_URL": JSON.stringify(apiBaseUrl),
      "import.meta.env.VITE_API_PREFIX": JSON.stringify(apiPrefix),
    },
    plugins: [react(), tailwindcss()],
    resolve: {
      alias: {
        "@": path.resolve(__dirname, "./src"),
      },
    },
    css: { preprocessorOptions: { scss: { api: "modern-compiler" } } },
    server: {
      port: 5173,
    },
    test: {
      environment: "jsdom",
      setupFiles: ["./tests/setup.ts"],
    },
  };
});
