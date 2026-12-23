import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

export default defineConfig({
  // the `@/` of tsconfig.json
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  test: {
    // `node`, not `jsdom`: what this package has to test is the API client
    // boundary, and DEC-0009 rule 2 keeps everything else here presentational.
    environment: "node",
    include: ["src/**/*.test.ts"],
  },
});
