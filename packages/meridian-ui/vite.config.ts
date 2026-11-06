import { resolve } from "node:path";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  build: {
    // false: the build script runs `tsc --emitDeclarationOnly` into this same
    // dist/ before `vite build`; Vite's default emptyOutDir would delete
    // those .d.ts files before writing its own bundle.
    emptyOutDir: false,
    lib: {
      entry: resolve(import.meta.dirname, "src/index.ts"),
      formats: ["es"],
      fileName: "index",
    },
    rollupOptions: {
      // React is the host's, not the library's: a second copy in a consumer's
      // bundle breaks hooks. DEC-0006's one-way dependency depends on this.
      external: ["react", "react-dom", "react/jsx-runtime"],
    },
  },
});
