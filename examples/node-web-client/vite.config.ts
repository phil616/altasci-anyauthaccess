import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { readFileSync } from "node:fs";
export default defineConfig({
  plugins: [
    react(),
    {
      name: "project-license-files",
      generateBundle() {
        for (const [fileName, path] of Object.entries({
          "LICENSE.txt": "../../LICENSE",
          "NOTICE.txt": "../../NOTICE",
          "Apache-2.0.txt": "../../LICENSES/Apache-2.0.txt",
        })) {
          this.emitFile({
            type: "asset",
            fileName,
            source: readFileSync(new URL(path, import.meta.url)),
          });
        }
      },
    },
  ],
  root: "ui",
  base: "/assets/",
  build: { outDir: "../public", assetsDir: "", emptyOutDir: true },
});
