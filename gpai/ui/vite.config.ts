import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// The employee UI (#573), served by the API at / from web/dist (gpai/platform/api/app.py). The build loads this
// file with Vite's module runner (package.json's build script), which writes no temporary file: in the factory's
// sandbox node_modules is the image's read-only copy.
export default defineConfig({
  base: "/",
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": "/src" } },
  build: { outDir: "dist", emptyOutDir: true },
});
