import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// The backend (FastAPI) runs on port 8000. The proxy makes `/api/...` calls from the page go there,
// so the browser sees ONE origin and we never fight CORS. SSE (EventSource) works through it too.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    proxy: { "/api": "http://127.0.0.1:8000" },
  },
});
