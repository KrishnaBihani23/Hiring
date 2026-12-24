// Reads the LOCAL Supabase stack's URL and keys from `supabase status`, so
// browser tests never touch the cloud project in the root .env. Nothing here
// is printed.
import { execSync } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";

export const REPO_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");

export interface LocalSupabase {
  apiUrl: string;
  anonKey: string;
  serviceRoleKey: string;
}

let cached: LocalSupabase | undefined;

export function localSupabase(): LocalSupabase {
  if (cached) return cached;
  const raw = execSync("npx supabase status -o json", {
    cwd: REPO_ROOT,
    stdio: ["ignore", "pipe", "ignore"],
  }).toString();
  const status = JSON.parse(raw.slice(raw.indexOf("{"))) as Record<string, string>;
  const apiUrl = status.API_URL;
  if (!apiUrl || !/^http:\/\/(127\.0\.0\.1|localhost)[:/]/.test(apiUrl)) {
    throw new Error("Local Supabase is not running (or is not local). Run `npx supabase start`.");
  }
  cached = {
    apiUrl,
    anonKey: status.ANON_KEY ?? status.PUBLISHABLE_KEY,
    serviceRoleKey: status.SERVICE_ROLE_KEY ?? status.SECRET_KEY,
  };
  return cached;
}
