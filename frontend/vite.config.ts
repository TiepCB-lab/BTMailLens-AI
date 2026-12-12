import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

const backend = process.env.BTMAILLENS_API_PROXY || "http://127.0.0.1:8088";

export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    port: 5178,
    strictPort: true,
    proxy: {
      "/api": {
        target: backend,
        changeOrigin: false,
      },
      "/health": {
        target: backend,
        changeOrigin: false,
      },
    },
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: "./src/setupTests.ts",
  },
});
