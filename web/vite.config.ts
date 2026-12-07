import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In development the API runs separately (uv run python -m swing serve) and
// Vite proxies /api to it, so the browser sees one origin and needs no CORS.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { "/api": "http://127.0.0.1:8000" },
  },
});
