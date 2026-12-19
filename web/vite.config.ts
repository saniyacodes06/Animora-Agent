import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// mode "library" is the public site: built from web/site/ (committed), videos from the bucket, no API
export default defineConfig(({ mode }) => ({
  base: "./",
  publicDir: mode === "library" ? "site" : "public",
  plugins: [react()],
  server: { port: 5174, proxy: { "/api": "http://127.0.0.1:8000" } },
}));
