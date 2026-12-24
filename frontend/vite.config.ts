import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv } from "vite";

// One .env file for the whole project, in the repo root (one level up).
// Only variables prefixed with VITE_ (Vite's default prefix) are exposed to
// browser code; everything else in that file, including
// SUPABASE_SERVICE_ROLE_KEY, is never bundled.
const ENV_DIR = "..";

// Defence in depth: refuse to build or serve if someone names a secret with
// the VITE_ prefix, which would publish it to every visitor.
const FORBIDDEN_PUBLIC_NAME = /SERVICE_ROLE|SECRET|PRIVATE|PASSWORD|LLM_API_KEY/i;

export default defineConfig(({ mode }) => {
  const publicEnv = loadEnv(mode, ENV_DIR, "VITE_");
  const leaked = Object.keys(publicEnv).filter((name) => FORBIDDEN_PUBLIC_NAME.test(name));
  if (leaked.length > 0) {
    throw new Error(
      `Refusing to expose secret-looking variables to the browser: ${leaked.join(", ")}. ` +
        "Remove the VITE_ prefix from them.",
    );
  }

  return {
    envDir: ENV_DIR,
    plugins: [react()],
    server: {
      port: 5173,
      strictPort: true,
    },
  };
});
