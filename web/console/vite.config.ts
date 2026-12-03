import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";
import { readFileSync } from "node:fs";

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, import.meta.dirname, "VITE_");
  const configured =
    env.VITE_API_BASE_URL ||
    (mode === "development"
      ? "http://127.0.0.1:8000"
      : "https://anyauth-api.example.com");
  const api = new URL(configured);
  if (
    !["http:", "https:"].includes(api.protocol) ||
    api.username ||
    api.password ||
    api.search ||
    api.hash ||
    api.pathname !== "/" ||
    (api.protocol === "http:" &&
      !["localhost", "127.0.0.1", "[::1]"].includes(api.hostname))
  ) {
    throw new Error(
      "VITE_API_BASE_URL must be an HTTPS API origin (HTTP is allowed only on localhost)",
    );
  }
  return {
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
    base: "/",
    define: { "import.meta.env.VITE_API_BASE_URL": JSON.stringify(api.origin) },
    build: { outDir: "dist", emptyOutDir: true, sourcemap: false },
    server: { host: "127.0.0.1", port: 5173, strictPort: true },
  };
});
