# Hiring Copilot

A web app that helps Indian students and freshers find jobs and companies,
match their resume, prepare applications, and track them.

This is the **foundation only**: auth, data model with Row Level Security,
a minimal API per module, a mobile-friendly shell UI, and local dev/deploy
scaffolding. No AI, job fetching, company discovery, scraping, or browser
automation is built yet.

## Stack

- **Frontend**: React + Vite + TypeScript + Tailwind (`/frontend`)
- **Backend**: FastAPI, Python 3.12 (`/backend`)
- **Database/Auth/Storage**: Supabase (Postgres, pgvector, email + password login, private file storage) (`/supabase`)
- **Containerization**: Docker, for the backend

## Project layout

```
backend/
  app/
    core/           config, JWT verification, logging, error handling, Supabase client
    auth/           verifies Supabase tokens, exposes /auth/me
    profiles/       user profile CRUD
    resumes/        resume upload/list/delete (private storage)
    jobs/           shared + user-pasted job listings
    companies/      read-only company directory
    matching/       placeholder - lists job_matches rows (no scoring yet)
    documents/      placeholder - lists generated_documents rows (none generated yet)
    applications/   application CRUD + status history (application_events)
    chat/           placeholder - route wired up, no AI chat yet
  tests/            pytest suite (see Testing below)
frontend/
  src/
    pages/          Dashboard, Jobs, Companies, Profile, Documents, Applications, Chat, Login
    components/     Layout (nav shell), EmptyState
    lib/            Supabase client, API fetch helper, auth context, shared types
supabase/
  migrations/       SQL migrations: schema + RLS policies + storage bucket policies
  config.toml       local Supabase CLI config
```

## Setup

### 1. Supabase project

Create a project at supabase.com (or run one locally with the Supabase CLI
and Docker: `supabase start` from the repo root, using `supabase/config.toml`).

Login is **email + password** (Supabase Auth). There is no public sign-up
page. Create users yourself in the dashboard (Authentication → Users → Add
user → Create new user, tick "Auto Confirm User"), and turn off public
sign-ups (Authentication → Sign In / Providers → "Allow new users to sign
up" off). Without that switch, anyone holding the public anon key could
still call the sign-up API directly, even though the app shows no sign-up form.
Local Supabase already has sign-up disabled in `supabase/config.toml`.

Google login code is kept but hidden. To turn it on later, set
`VITE_ENABLE_GOOGLE_LOGIN=true`, enable the Google provider in Supabase and
add your OAuth credentials and redirect URL.

Apply the migrations in `supabase/migrations/` in order (via `supabase db push`,
`supabase migration up`, or by running each file's SQL in the SQL editor).

### 2. Environment variables

There is **one** `.env` file, in the repo root, used by both the backend
and the frontend (`frontend/vite.config.ts` sets `envDir: ".."`). A
`frontend/.env` is ignored. Copy `.env.example` to `.env` at the repo root
and fill in:

- `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY`
- `SUPABASE_JWT_ISSUER` (`https://<project-ref>.supabase.co/auth/v1`)
- `SUPABASE_JWKS_URL` (`https://<project-ref>.supabase.co/auth/v1/.well-known/jwks.json`)
- `VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY` (same project, for the frontend)
- `VITE_API_BASE_URL=http://localhost:8010`

Only variables starting with `VITE_` reach the browser bundle. The build
refuses to run if a `VITE_` variable name looks like a secret
(`SERVICE_ROLE`, `SECRET`, `PRIVATE`, `PASSWORD`, `LLM_API_KEY`).

**Never commit `.env`.** Only `.env.example` (with placeholders) is tracked.

The backend always loads the root `.env` (resolved from `backend/app/core/config.py`'s
own file location, not the process's current working directory) - it works
the same whether you run `uvicorn` from `backend/` or from the repo root.
A real environment variable with the same name still takes priority over
the `.env` file.

### 3. Backend

```bash
cd backend
py -3.12 -m venv .venv
.venv\Scripts\activate       # Windows
pip install -r requirements-dev.txt
uvicorn app.main:app --reload --port 8010
```

Or with Docker (from the repo root, after creating `.env`):

```bash
docker compose up --build
```

The backend runs on port **8010** (8000 is used by another project on this
machine). API will be at `http://localhost:8010`. Health check: `GET /health`.

### 4. Frontend

```bash
cd frontend
npm install
npm run dev
```

App will be at `http://localhost:5173`.

## Testing

```bash
cd backend
.venv\Scripts\python.exe -m pytest tests/ -v
```

- `tests/test_health.py`, `tests/test_auth_tokens.py`: run anywhere, no
  external services needed. Cover missing/invalid/expired/wrong-audience/
  wrong-issuer tokens, the RS256/ES256 allowlist, and rejection of HS256
  and "none" - all against the real JWT verification code, using an
  in-memory fake JWKS.
- `tests/test_rls_cross_user.py`: needs a **real local Supabase** (RLS
  cannot be faked with SQLite or mocks). Requires Docker Desktop running,
  then `npx supabase start` from the repo root (migrations apply
  automatically). If Supabase isn't reachable at `127.0.0.1:54321`, these
  tests are **skipped** with a clear reason - not silently passed. Covers
  cross-user read/write/delete on every user table, job ownership rules
  (can't create a shared job, can't change a job's owner, can't see
  another user's pasted job), can't link a job_matches/applications row
  to another user's private job, storage read/upload/overwrite/delete
  across user folders, write-denial on companies/company_contacts, and
  that an anonymous (not logged in) caller can read no table and no file.

## Security notes

- Every private endpoint verifies the Supabase JWT's signature (via JWKS),
  expiry, issuer and audience. The user id is taken only from the token's
  `sub` claim, never from a request body or query param. Only RS256 and
  ES256 are accepted; HS256 and "none" are rejected outright, and the
  algorithm is cross-checked against the JWK's own key type so a token
  can't claim an algorithm its key wasn't meant for.
- The backend's Supabase client uses the **service role key**, which
  bypasses Row Level Security. Every query in `app/*/router.py` filters by
  `user_id` (or the jobs "shared or own" rule) explicitly in code, in
  addition to RLS protecting direct database/API access.
- `job_matches` and `applications` can only reference a job the inserting
  user can actually see (shared, or their own) - enforced in migration
  `0009_restrict_job_linkage.sql`, because a foreign key alone does not
  apply the referenced table's RLS policy.
- The resumes storage bucket is private; files are stored under
  `{user_id}/...` and storage policies restrict access to that prefix.
- Structured JSON logs never include tokens, emails, names, or file
  contents - only ids, paths and status codes.
- CORS is restricted to `BACKEND_CORS_ORIGINS` (defaults to the local
  frontend origin only).

## Deployment

Deployment config (`backend/Dockerfile`, root `docker-compose.yml`) is
prepared but **nothing has been deployed**. To deploy the backend, build
the Docker image and run it with real environment variables behind HTTPS;
point the frontend's `VITE_API_BASE_URL` at that backend and deploy the
Vite build output (`frontend/dist`) to any static host.
