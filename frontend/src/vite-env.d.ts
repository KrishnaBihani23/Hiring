/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_SUPABASE_URL: string;
  readonly VITE_SUPABASE_ANON_KEY: string;
  readonly VITE_API_BASE_URL: string;
  /** "true" to show the Google button. Anything else (or unset) hides it. */
  readonly VITE_ENABLE_GOOGLE_LOGIN?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
