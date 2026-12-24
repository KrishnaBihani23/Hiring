# Hiring Copilot

A web app that helps Indian students and freshers find jobs and companies,
match their resume, prepare applications, and track them.

Built so far: email + password login, a data model with Row Level Security,
a minimal API per module, a mobile-friendly UI, **resume upload with AI
extraction into an editable, reviewable profile**, and job preferences.
Not built yet: matching, job fetching, company discovery, scraping, chat,
browser automation.

## Stack

- **Frontend**: React + Vite + TypeScript + Tailwind (`/frontend`)
- **Backend**: FastAPI, Python 3.12 (`/backend`)
- **Database/Auth/Storage**: Supabase (Postgres, email + password login, private file storage) (`/supabase`)
- **AI**: any OpenAI-compatible chat completions API (optional)
- **Containerization**: Docker, for the backend

## Project layout

```
backend/
  app/
    core/           config, JWT verification, logging, error handling, Supabase client
    auth/           verifies Supabase tokens, exposes /auth/me
    profiles/       basic profile + job preferences
    resumes/        upload checks, text extraction, contact detection, AI extraction,
                    background processing worker
    profile_items/  extracted/entered education, jobs, projects, skills... with review
    llm/            LLM provider interface + OpenAI-compatible client
    jobs/ companies/ applications/   (from the foundation)
    matching/ documents/ chat/       placeholders
  scripts/          try_sample_resumes.py
  tests/            pytest suite (see Testing)
frontend/
  src/pages/        Dashboard, Jobs, Companies, Profile, Documents, Applications, Chat, Login
  src/components/profile/   resume upload, review, items, basic details, preferences
  e2e/              Playwright browser tests
supabase/
  migrations/       schema + RLS + storage policies (0000-0011)
  config.toml       local Supabase CLI config
```

## Setup

### 1. Supabase project

Create a project at supabase.com (or run one locally, see "Run locally").

Login is **email + password** (Supabase Auth). There is no public sign-up
page. Create users yourself in the dashboard (Authentication → Users → Add
user → Create new user, tick "Auto Confirm User"), and turn off public
sign-ups (Authentication → Sign In / Providers → "Allow new users to sign
up" off). Without that switch, anyone holding the public anon key could
still call the sign-up API directly, even though the app shows no sign-up form.
Local Supabase already has sign-up disabled in `supabase/config.toml`.

The backend accepts only **RS256/ES256** access tokens. In the dashboard,
check Project Settings → JWT Keys: the current signing key must be an
asymmetric key (ECC P-256 or RSA), not the legacy HS256 secret.

Google login code is kept but hidden. To turn it on later, set
`VITE_ENABLE_GOOGLE_LOGIN=true`, enable the Google provider in Supabase and
add your OAuth credentials and redirect URL.

Apply the migrations in `supabase/migrations/` in order (`supabase db push`,
or each file's SQL in the SQL editor).

### 2. Environment variables

There is **one** `.env` file, in the repo root, used by both the backend
and the frontend (`frontend/vite.config.ts` sets `envDir: ".."`). A
`frontend/.env` is ignored. Copy `.env.example` to `.env` and fill in:

- `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY`
- `SUPABASE_JWT_ISSUER` (`https://<project-ref>.supabase.co/auth/v1`)
- `SUPABASE_JWKS_URL` (`https://<project-ref>.supabase.co/auth/v1/.well-known/jwks.json`)
- `VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY` (same project, for the frontend)
- `VITE_API_BASE_URL=http://localhost:8010`
- Optional AI: `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY` (see below)

Only variables starting with `VITE_` reach the browser bundle. The build
refuses to run if a `VITE_` variable name looks like a secret
(`SERVICE_ROLE`, `SECRET`, `PRIVATE`, `PASSWORD`, `LLM_API_KEY`).

**Never commit `.env`.** Only `.env.example` (with placeholders) is tracked.

The backend always loads the root `.env` (resolved from `backend/app/core/config.py`'s
own location, not the working directory). A real environment variable with
the same name takes priority over the `.env` file - the tests and the
browser tests rely on this to point at local Supabase.

### 3. AI (optional)

`LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY` configure any OpenAI-compatible
`/chat/completions` API. Structured output (`LLM_RESPONSE_FORMAT=json_schema`)
is used by default; use `json_object` for providers that only support JSON
mode. Timeouts, retries, input size, output tokens and a per-user daily
limit are in `.env.example`.

**Without a key the app still works**: uploads are stored and checked,
contact details are found by code, and the user enters everything else by
hand. Adding a key later lets the user press "Process with AI".

## Run locally

Ports: backend **8010** (8000 is used by another project on this machine),
frontend 5173, local Supabase 54321.

```bash
# 1. Local Supabase (Docker Desktop must be running). Local only - never --linked.
npx supabase@3.8.0 start
npx supabase@3.8.0 db reset --local     # re-apply all migrations from zero (wipes local data)

# 2. Backend
cd backend
py -3.12 -m venv .venv
.venv\Scripts\activate                   # Windows
pip install -r requirements-dev.txt
uvicorn app.main:app --reload --port 8010

# 3. Frontend (another terminal)
cd frontend
npm install
npm run dev                              # http://localhost:5173
```

Or the backend with Docker, from the repo root: `docker compose up --build`
(publishes `http://localhost:8010`).

### Local development setup (local Supabase)

Use this when you develop against the Supabase stack on your own machine,
for example when `*.supabase.co` is not reachable from your network.

1. Keep a copy of the cloud settings: `.env.cloud` (Git-ignored, like `.env`
   and `.env.*.local`).
2. In the root `.env`, set these from `npx supabase@3.8.0 status`:
   - `SUPABASE_URL`, `VITE_SUPABASE_URL` = `API_URL` (`http://127.0.0.1:54321`)
   - `SUPABASE_ANON_KEY`, `VITE_SUPABASE_ANON_KEY` = `ANON_KEY`
   - `SUPABASE_SERVICE_ROLE_KEY` = `SERVICE_ROLE_KEY`
   - `SUPABASE_JWT_ISSUER` = `http://127.0.0.1:54321/auth/v1`, which must
     match the token's `iss` exactly (`127.0.0.1`, not `localhost`)
   - `SUPABASE_JWKS_URL` = `http://127.0.0.1:54321/auth/v1/.well-known/jwks.json`
   - `VITE_API_BASE_URL` = `http://localhost:8010`
3. Create a user with the local Studio (http://127.0.0.1:54323 →
   Authentication → Add user, "Auto Confirm User").
4. Start everything:

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\start-dev.ps1
   ```

   It checks Docker, starts local Supabase if needed, checks that ports 8010
   and 5173 are free (if not, it shows which program uses them and stops; it
   never kills anything), then opens the backend and the frontend in two new
   terminals.

The backend reads `.env` only at start-up, and `--reload` does not watch
`.env`. **Restart the backend after changing `.env`.** Otherwise it keeps
the old settings, and a local token gets `401 Invalid token`.

**Switch back to the cloud project:** stop the backend and frontend, then
`Copy-Item .env.cloud .env` (or copy back only the eight values above), and
start again. Local data stays in the local Supabase Docker volumes;
`npx supabase@3.8.0 stop` keeps it, while `db reset` and `stop --no-backup`
delete it.

Resume processing runs in a background thread inside the backend process
(`RESUME_WORKER_ENABLED=true`). Jobs are stored in the database, so a
restart loses nothing: a resume left in "processing" is picked up again
after `RESUME_STALE_AFTER_SECONDS` (default 10 minutes), up to
`RESUME_MAX_ATTEMPTS` times.

## Resume processing

1. **Upload** (PDF or DOCX, max 5 MB, after the user agrees to AI
   processing). The real file type is read from the bytes; the extension
   must match. DOCX archives are inspected for zip bombs, macros and XML
   entities before anything is stored. Old `.doc` and password-protected
   Word files are rejected with a clear message. The original goes to the
   private bucket under `{user_id}/{random id}.pdf|docx` and is never
   modified (its SHA-256 is checked before processing).
2. **Text extraction** with pypdf / python-docx (PyMuPDF is not used: AGPL),
   in a child process with a timeout (and a memory cap on Linux). Encrypted,
   corrupt, empty, over-20-page and scanned (no text) files fail with a
   clear message; scanned files point the user to manual entry.
3. **Contacts by code**: email addresses, phone numbers and links are
   found with regular expressions; emails and phone numbers are removed
   from the text before the AI sees it.
4. **AI extraction** into education, experience, internships, projects,
   skills, certifications and achievements, as strict structured output.
   The resume is passed as delimited data and the prompt says it is never
   instructions; sentences that look like instructions to an AI are removed
   first (heuristic). Every item must quote its source; **code checks** that
   the quote and every field value appear in the resume, or drops/clears
   them.
5. **Review**: each item is its own row (`profile_items`) with id, user,
   source resume, exact source text and verified status
   (`verified` / `user_edited` / `user_entered`). Nothing is confirmed
   automatically. A new resume never changes confirmed items: matching
   items are shown side by side ("changed") or as duplicates ("same"), and
   the user chooses.

Statuses: `uploaded → processing → needs_review → completed`, or `failed`
(with a retry button when retrying can help).

Try the extraction on three made-up resumes:

```bash
cd backend
.venv\Scripts\python.exe -m scripts.try_sample_resumes          # real LLM from .env, if a key is set
.venv\Scripts\python.exe -m scripts.try_sample_resumes --fake   # offline fake
```

## Testing

Everything runs against **local** Supabase only (`conftest.py` and
`playwright.config.ts` force local values over the root `.env`).

```bash
cd backend
.venv\Scripts\python.exe -m pytest tests/ -v

cd frontend
npm run lint
npx tsc -b
npm run build
npm run test:e2e        # Playwright: own fake LLM (8099), backend (8020) and Vite (5174), so dev servers can stay open
```

- No services needed: `test_health`, `test_auth_tokens` (real JWT code,
  fake JWKS: RS256/ES256 allowlist, HS256/"none" rejected),
  `test_resume_files` (bad files), `test_contacts`, `test_llm_extraction`
  (fake LLM: output checks, prompt injection, invalid output; HTTP client
  timeouts/retries/token limits against a mock transport).
- Need local Supabase (skipped, not passed, when it isn't running):
  `test_api_local` (real ES256 tokens), `test_rls_cross_user` (cross-user
  access on every table, links to other users' records, storage, anonymous
  access, backend-only tables), `test_resume_pipeline_local` (upload to
  review, re-upload diffs, retry, stuck-job recovery, daily limit,
  deletion, no-LLM mode, logs).
- Browser (`frontend/e2e`): login, wrong password vs unknown email, refresh,
  logout, private page without login, and the full Profile page flow.

## Security notes

- Every private endpoint verifies the Supabase JWT's signature (via JWKS),
  expiry, issuer and audience. The user id comes only from the token's
  `sub` claim. Only RS256 and ES256 are accepted.
- The backend uses the **service role key**, which bypasses RLS; every
  query also filters by `user_id` in code.
- Links between user rows use composite foreign keys `(x_id, user_id)`, so
  no row can point at another user's application, document, resume or
  profile item - enforced for every role, including the service role. Job
  references are checked by a trigger (shared job, or the user's own).
- `resumes`, `resume_texts`, `profile_items` and `llm_usage` are written only
  by the backend; users can read their own rows. Users cannot write to the
  storage bucket directly either.
- Logs never contain resume text, emails, names or tokens: only ids, codes
  and counts. Exception messages are dropped from logs (a database error
  can quote a row).
- CORS is restricted to `BACKEND_CORS_ORIGINS`.

## Deployment

Deployment config (`backend/Dockerfile`, root `docker-compose.yml`) is
prepared but **nothing has been deployed**.
