import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";

// L'application construite est servie par l'API locale (src/estran/api/statique).
// En développement (« pnpm dev »), Vite relaie /api et /polices vers « estran interface ».
const api = process.env.ESTRAN_API ?? "http://127.0.0.1:8765";

export default defineConfig({
  plugins: [react()],
  build: {
    outDir: fileURLToPath(new URL("../src/estran/api/statique", import.meta.url)),
    emptyOutDir: true,
    sourcemap: false,
    // ECharts (~560 ko) est isolé dans le morceau des pages à graphiques, chargé à la demande.
    chunkSizeWarningLimit: 700,
  },
  server: {
    proxy: {
      "/api": { target: api, changeOrigin: true },
      "/polices": { target: api, changeOrigin: true },
    },
  },
});
