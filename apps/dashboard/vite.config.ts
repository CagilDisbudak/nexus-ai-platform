/// <reference types="vitest/config" />
import { fileURLToPath, URL } from "node:url";

import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const apiTarget = process.env.NEXUS_API_PROXY_TARGET ?? "http://127.0.0.1:8301";
const gatewayTarget = process.env.NEXUS_GATEWAY_PROXY_TARGET ?? "http://127.0.0.1:8302";
const knowledgeTarget = process.env.NEXUS_KNOWLEDGE_PROXY_TARGET ?? "http://127.0.0.1:8303";
const agentsTarget = process.env.NEXUS_AGENTS_PROXY_TARGET ?? "http://127.0.0.1:8304";
const hubTarget = process.env.NEXUS_HUB_PROXY_TARGET ?? "http://127.0.0.1:8306";
const sandboxTarget = process.env.NEXUS_SANDBOX_PROXY_TARGET ?? "http://127.0.0.1:8308";

// Mirrors the edge routing (infrastructure/docker/edge/nginx.conf). The proxy keeps the browser's Host
// header (changeOrigin: false) so the control plane's same-origin check for the refresh-token cookie
// endpoints sees the dashboard origin. Gateway, knowledge, agent engine, MCP hub, and sandbox runner keys
// come first:
// Vite matches proxy keys in order, and keys starting with "^" are regular expressions. Responses are
// streamed, so SSE stays unbuffered.
const proxy = {
  "/api/v1/llm": { target: gatewayTarget, changeOrigin: false },
  "/api/v1/knowledge": { target: knowledgeTarget, changeOrigin: false },
  "/api/v1/agents": { target: agentsTarget, changeOrigin: false },
  "/api/v1/integrations": { target: hubTarget, changeOrigin: false },
  "/api/v1/sandboxes": { target: sandboxTarget, changeOrigin: false },
  "^/api/v1/organizations/[^/]+/(model-providers|models|budgets|llm-usage|model-health)(/|\\?|$)": {
    target: gatewayTarget,
    changeOrigin: false,
  },
  "/api": { target: apiTarget, changeOrigin: false },
  "/.well-known": { target: apiTarget, changeOrigin: false },
};

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
  },
  server: { port: 8305, strictPort: true, proxy },
  preview: { port: 8305, strictPort: true, proxy },
  // Source maps are opt-in (NEXUS_SOURCEMAP=true) so production images do not publish them by default.
  build: {
    sourcemap: process.env.NEXUS_SOURCEMAP === "true",
    target: "es2023",
    rolldownOptions: {
      output: {
        // Long-lived vendor chunks keep browser caches warm across application releases.
        codeSplitting: {
          groups: [
            {
              name: "vendor-react",
              test: /node_modules[\\/](react|react-dom|scheduler|react-router|@tanstack|zustand)[\\/]/,
              priority: 20,
            },
            {
              name: "vendor-ui",
              test: /node_modules[\\/](radix-ui|@radix-ui|@floating-ui|lucide-react|sonner|class-variance-authority|clsx|tailwind-merge)[\\/]/,
              priority: 10,
            },
          ],
        },
      },
    },
  },
  test: {
    environment: "jsdom",
    globals: false,
    setupFiles: ["./src/test/setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
    css: false,
    restoreMocks: true,
  },
});
