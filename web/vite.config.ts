import { defineConfig } from "vite";
import app from "./package.json" with { type: "json" };

// base "./": all paths are relative, the page works from any static host
// (static hosting in a subfolder).
export default defineConfig({
  base: "./",
  plugins: [{
    name: "app-version",
    transformIndexHtml: html => html.replace("__APP_VERSION__", app.version),
  }],
  build: {
    target: "es2022",
    outDir: "dist",
    emptyOutDir: true,
    sourcemap: false,
    chunkSizeWarningLimit: 2000,
    license: { fileName: "third-party-js.md" },
  },
  worker: {
    format: "es",
  },
  server: {
    headers: {
      "Cross-Origin-Opener-Policy": "same-origin",
    },
  },
});
