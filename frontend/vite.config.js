/// <reference types="vitest" />
import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv } from "vite";
export default defineConfig(function (_a) {
    var mode = _a.mode;
    var NGROK_HOST = loadEnv(mode, ".", "").NGROK_HOST;
    return {
        plugins: [react()],
        server: {
            port: 5173,
            allowedHosts: NGROK_HOST ? [NGROK_HOST] : [],
            proxy: {
                "/api": {
                    target: "http://127.0.0.1:8000",
                    changeOrigin: true,
                },
                "/health": {
                    target: "http://127.0.0.1:8000",
                    changeOrigin: true,
                },
            },
        },
        test: {
            environment: "jsdom",
            setupFiles: ["./tests/setup.ts"],
        },
    };
});
