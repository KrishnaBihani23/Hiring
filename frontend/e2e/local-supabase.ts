// Reads the THROWAWAY TEST Supabase stack's URL and keys from
// `supabase status`, so browser tests never touch the dev stack on 54321 or
// the cloud project in the root .env. Start it with scripts/start-test-db.ps1.
// Nothing here is printed.
import { execSync } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";

export const REPO_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
// The test project lives in testdb/supabase (project id "hiring-test").
const TEST_WORKDIR = path.join(REPO_ROOT, "testdb");
const DEV_API_URL = "http://127.0.0.1:54321";

export interface LocalSupabase {
  apiUrl: string;
  anonKey: string;
  serviceRoleKey: string;
}

let cached: LocalSupabase | undefined;

export function localSupabase(): LocalSupabase {
  if (cached) return cached;
  const raw = execSync(`npx supabase status -o json --workdir "${TEST_WORKDIR}"`, {
    cwd: REPO_ROOT,
    stdio: ["ignore", "pipe", "ignore"],
  }).toString();
  const status = JSON.parse(raw.slice(raw.indexOf("{"))) as Record<string, string>;
  const apiUrl = status.API_URL;
  if (!apiUrl || !/^http:\/\/(127\.0\.0\.1|localhost)[:/]/.test(apiUrl)) {
    throw new Error("The test Supabase stack is not running. Run scripts/start-test-db.ps1.");
  }
  if (apiUrl.replace(/\/$/, "") === DEV_API_URL) {
    // Refuse the dev stack outright: browser tests create and delete data.
    throw new Error(`Browser tests must not run against the dev stack (${DEV_API_URL}). ` +
      "Run scripts/start-test-db.ps1 and try again.");
  }
  cached = {
    apiUrl,
    anonKey: status.ANON_KEY ?? status.PUBLISHABLE_KEY,
    serviceRoleKey: status.SERVICE_ROLE_KEY ?? status.SECRET_KEY,
  };
  return cached;
}
