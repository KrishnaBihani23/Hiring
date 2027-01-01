import path from "node:path";
import { defineConfig } from "@playwright/test";
import { localSupabase, REPO_ROOT } from "./e2e/local-supabase";

// Browser tests run the real frontend (Vite) and the real backend against the
// LOCAL Supabase stack only. Real environment variables take priority over
// the root .env in both Vite and the backend, so the cloud values in .env are
// never used here.
const local = localSupabase();
// Test ports differ from the dev ports (8010 / 5173), so the tests can run
// while the dev servers are open. Override with E2E_*_PORT if one is busy.
const FRONTEND_PORT = Number(process.env.E2E_FRONTEND_PORT ?? 5174);
const BACKEND_PORT = Number(process.env.E2E_BACKEND_PORT ?? 8020);
const FAKE_LLM_PORT = Number(process.env.E2E_FAKE_LLM_PORT ?? 8099);
const frontendUrl = `http://127.0.0.1:${FRONTEND_PORT}`;
const python = path.join(REPO_ROOT, "backend", ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [["list"]],
  use: { baseURL: frontendUrl, trace: "off" },
  webServer: [
    {
      command: `"${python}" -m tests.fake_llm_server --port ${FAKE_LLM_PORT}`,
      cwd: path.join(REPO_ROOT, "backend"),
      url: `http://127.0.0.1:${FAKE_LLM_PORT}/health`,
      reuseExistingServer: false,
      timeout: 30_000,
    },
    {
      command: `"${python}" -m uvicorn app.main:app --host 127.0.0.1 --port ${BACKEND_PORT}`,
      cwd: path.join(REPO_ROOT, "backend"),
      url: `http://127.0.0.1:${BACKEND_PORT}/health`,
      reuseExistingServer: false,
      timeout: 60_000,
      env: {
        SUPABASE_URL: local.apiUrl,
        SUPABASE_ANON_KEY: local.anonKey,
        SUPABASE_SERVICE_ROLE_KEY: local.serviceRoleKey,
        SUPABASE_JWT_ISSUER: `${local.apiUrl}/auth/v1`,
        SUPABASE_JWKS_URL: `${local.apiUrl}/auth/v1/.well-known/jwks.json`,
        BACKEND_CORS_ORIGINS: frontendUrl,
        // A local fake OpenAI-compatible server (no real AI, no real key).
        LLM_BASE_URL: `http://127.0.0.1:${FAKE_LLM_PORT}/v1`,
        LLM_MODEL: "fake-llm",
        LLM_API_KEY: "fake-local-test-key",
        RESUME_WORKER_ENABLED: "true",
        // Never a real search key in tests; no background discovery.
        TAVILY_API_KEY: "",
        DISCOVERY_WORKER_ENABLED: "false",
        RESUME_WORKER_POLL_SECONDS: "0.5",
        LOG_LEVEL: "WARNING",
        // All tests share one worker and one IP (127.0.0.1); a production-
        // sized per-IP limit would throttle the suite itself, not a real user.
        RATE_LIMIT_PER_MINUTE: "100000",
      },
    },
    {
      command: `npx vite --host 127.0.0.1 --port ${FRONTEND_PORT} --strictPort`,
      url: frontendUrl,
      reuseExistingServer: false,
      timeout: 60_000,
      env: {
        VITE_SUPABASE_URL: local.apiUrl,
        VITE_SUPABASE_ANON_KEY: local.anonKey,
        VITE_API_BASE_URL: `http://127.0.0.1:${BACKEND_PORT}`,
        VITE_ENABLE_GOOGLE_LOGIN: "false",
      },
    },
  ],
});
