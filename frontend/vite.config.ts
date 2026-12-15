import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    strictPort: true, // the backend CORS allows only this port
    proxy: { "/api": "http://localhost:8000" },
  },
});
