import { fileURLToPath } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  server: { proxy: { "/api": process.env.API_URL ?? "http://127.0.0.1:8000" } },
  preview: { proxy: { "/api": process.env.API_URL ?? "http://127.0.0.1:8000" } },
  build: { sourcemap: false, target: ["chrome111", "edge111", "firefox128", "safari16.4"] },
  test: { environment: "jsdom", globals: true, testTimeout: 30_000, setupFiles: "./tests/setup.ts", include: ["tests/**/*.test.{ts,tsx}"] },
});
