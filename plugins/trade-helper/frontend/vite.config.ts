import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  base: "/",
  build: { outDir: "../src/trade_helper/workbench_static", emptyOutDir: true, sourcemap: false },
});
