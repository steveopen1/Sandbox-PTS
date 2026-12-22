import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Served at /sandbox-pts/ (gateway direct: web/sandbox-pts; ALKAID shell: same-origin proxy /sandbox-pts/).
export default defineConfig({
  plugins: [react()],
  base: "/sandbox-pts/",
  build: { outDir: "dist", emptyOutDir: true },
});
