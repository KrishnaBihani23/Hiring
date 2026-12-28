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

## Company discovery (Pune)

Finds small and medium companies with a Pune office and their **official**
contacts. Code lives in `backend/app/discovery`, `app/web` and `app/search`.

1. **Search** (Tavily, `TAVILY_API_KEY`). Searches are generated by area
   (Baner, Hinjewadi, Kharadi, Viman Nagar, Magarpatta, Wakad), industry and
   size (startup / small / mid-size). A search run in the last 30 days is
   not repeated. Job portals, directories, review sites, social media and
   news sites are excluded, and the remaining results are de-duplicated
   by domain.
2. **Read the company's own site**: home, about, contact and careers pages
   only, at most 6 pages. robots.txt is followed (a missing file allows
   reading; a server error or 401/403 counts as "disallow"), with at least
   1 s between requests to one site (or the site's Crawl-delay, up to 10 s),
   timeouts and a 2 MB size cap. Only GET requests are made. Login and
   CAPTCHA pages stop the site, and nothing is submitted or bypassed.
   Private, internal and special addresses are blocked before every
   request, on every redirect, and again when connecting (against DNS
   changes). Environment proxies are ignored.
3. **Is it an employer with a Pune office?** The **Pune office** must be an
   address the company publishes: the line naming Pune has to read like an
   address field, not prose, and must carry a 411xxx/412xxx PIN code or a
   street number. A sentence such as "graduates move to Pune for work", or a
   list of places a firm can register an office for you, is not proof.
   A site whose own title, description or text says it is a business
   directory, company database, job portal, property marketplace, city guide
   or news site is rejected (`directory_or_portal`), as is lodging such as a
   PG or hostel (`not_an_employer`). These rejections skip the AI step.
   Each company also gets a **type** - `employer`, `training_institute`,
   `staffing_agency` or `unknown` - set only from the site's own words, with
   the quote and its page stored. Training institutes sell courses rather
   than hire, so the Companies page hides them unless "Show training
   institutes" is ticked, and their careers pages are never read as jobs.
   A size is only ever shown with proof, so a company with no stated
   headcount can never appear under the small or medium filter.
4. **By code**: the company name (search-engine page titles such as
   "Top software company in Pune" are not used as a name), emails, phones,
   contact form, careers page, job-board links, and the size only when the
   site states a number of employees ("size not confirmed" otherwise).
   Emails are kept only on the company's own domain and only for
   business or hiring inboxes (`hr@`, `careers@`, `info@`…). Personal
   addresses (`firstname.lastname@`) are never saved and emails are never
   guessed. A person's name is kept only when the careers or contact page
   lists them for hiring next to a hiring address. Every contact has its
   `source_url` and `last_verified_at`.
5. **AI**: only industry, size (with a quote that code checks against the
   site) and a short description. Website text is passed as delimited data,
   AI-directed sentences are removed first, and the output is checked.
6. **Background**: runs are claimed from the database (`discovery_runs`:
   queued → running → completed / failed, with retry; runs stuck after a
   restart are picked up again). Companies are rechecked weekly. Contacts
   then mirror the site, and a site that fails 3 rechecks in a row is
   hidden. Daily limits for all users together: searches
   (`DISCOVERY_DAILY_SEARCH_LIMIT`), AI tokens and AI cost (when prices are
   set). A user may start `DISCOVERY_USER_RUNS_PER_DAY` searches a day from
   the Companies page when a filter shows few results.

### AI budgets

Three daily budgets, counted across all users and kept apart
(`backend/app/core/budget.py`):

| Budget | Spent by | Limits |
|---|---|---|
| `user` | resume extraction a signed-in person asked for | `USER_DAILY_LLM_TOKEN_LIMIT`, `USER_DAILY_LLM_COST_LIMIT_USD` |
| `discovery` | company discovery in the background | `DISCOVERY_DAILY_LLM_TOKEN_LIMIT`, `DISCOVERY_DAILY_LLM_COST_LIMIT_USD` |
| `jobs` | reading careers pages in the background | `JOBS_DAILY_LLM_TOKEN_LIMIT`, `JOBS_DAILY_LLM_COST_LIMIT_USD` |

Background work can never spend the user budget: each area books against its
own counter, so a busy crawl cannot stop someone uploading a resume, and a
user's uploads cannot starve the crawl. Cost limits apply only when
`LLM_*_COST_PER_MTOK` are set.

Run it now instead of waiting for the worker:

```bash
cd backend
.venv\Scripts\python.exe -m scripts.run_discovery --target 30
```

**Tavily terms** (checked on 25 Dec 2026: Terms "Last updated: May 4, 2026",
Acceptable Use Policy "Last updated: October 21, 2026"). Neither has an
explicit retention or caching limit on API results. The restrictions that
matter here:
- The Services are "solely for Customer's internal business purposes,
  including for integration with Customer Applications".
- You may not "license, sublicense, resell, distribute…" the Services, nor
  build a competing product.
- The AUP forbids "scrape, extract, harvest, or index the Services
  (including any data or content made available through the Services) by
  automated means, except as expressly permitted". Using the API is
  permitted, but building an index out of Tavily's results is not.
- Tavily may ask about "person-level profiling, … bulk person-level
  collection, resale".
- No "automated decisions without human oversight" in employment.
- Tavily may use inputs and outputs of its AI features for training.

This app therefore keeps Tavily results **only in memory**. It stores only
the query text and the company website addresses found, and every saved
company fact comes from the company's own website. It collects no
person-level data apart from a hiring contact's name that the company
itself publishes. Re-check the terms before going commercial.

## Jobs

Code lives in `backend/app/jobs`.

- **Sources**: only the official public job APIs (no login, no key):
  Greenhouse (`boards-api.greenhouse.io/v1/boards/{token}/jobs`), Lever
  (`api.lever.co/v0/postings/{site}`), Ashby
  (`api.ashbyhq.com/posting-api/job-board/{name}`). For other careers
  pages, the app reads only schema.org `JobPosting` data on the page, and
  only when robots.txt allows it. If robots.txt or a login stops that, the
  Companies page shows the careers link instead.
- **Boards are found automatically**: from links and embeds on discovered
  companies' own websites, and from web search limited to the board
  domains ("software engineer Pune" and similar). Each board search runs
  at most weekly and counts towards the daily search limit.
- **One common format** (`jobs` table): title, company, description,
  locations, `cities` (`pune`, `bengaluru`, `remote_india`), remote, type,
  department, original job and apply links, posted / first seen / last
  checked / closed dates. Only Pune, Bengaluru and remote jobs open to
  India are kept. Remote counts as open to India when it names India or
  Asia/APAC, says worldwide, or the company has a confirmed Indian office.
  "Remote - US" and "Anywhere in Ireland" are dropped.
- **Fresher / internship** is set only when the title or text says so
  (intern, fresher, entry level, graduate trainee, 0–2 years, no
  experience required…). Never for senior titles or when 2+ years are
  required. The matching text is saved and shown as evidence.
- **Duplicates**: one row per posting (`source` + id). The same company,
  title and cities from a second board is skipped.
- **Refresh**: each board daily. A job is closed only after a
  **successful** fetch of its board no longer lists it. Failed fetches
  (errors, timeouts, bad JSON, 404) change no job and are retried after
  1 h, 6 h, then daily. A board is dropped only after 3 "not found" in a
  row, or when robots.txt or a login blocks it.
- **Pasted jobs**: users can paste a description and link. These rows are
  private to that user (RLS + API), and the server never opens the link
  (LinkedIn or otherwise).
- **LinkedIn**: the app only builds links to LinkedIn job search (role,
  location, fresher/internship, remote, past week) and to a people search
  for a company's recruiters. It never fetches, scrapes or automates
  LinkedIn.
- **Saved jobs** (`saved_jobs`, RLS own): a user can save only jobs they
  can see, and Postgres enforces this too.

Collect now instead of waiting for the worker:

```bash
cd backend
.venv\Scripts\python.exe -m scripts.collect_jobs              # web search for boards (if TAVILY_API_KEY) + refresh all
.venv\Scripts\python.exe -m scripts.collect_jobs --no-search  # refresh known boards only
```

### Careers pages without structured data

When a company's careers page publishes no schema.org `JobPosting`, the open
roles are read from the page text by **code** first
(`backend/app/jobs/careers_text.py`), under the same robots.txt, rate, size
and address limits as the rest of the crawler. A line is only kept when it
names a role, ends on that role, and is not an invitation ("we are always
hiring"), a heading, a service the company sells or a course it teaches - so
a page that only invites applications produces no jobs at all. Every title
must appear on the page word for word, and each job stores the `source_url`
it was read from. Anything the page does not state is left as **not
mentioned**, never guessed.

A role on a company whose Pune office is confirmed is shown under Pune from
that confirmed address, but it is **not** a confirmed job location: the
posting itself said nothing. Those rows carry `location_confirmed = false`,
are labelled **"Pune company, job location not mentioned"** wherever a
location would appear, and are counted apart from jobs whose own posting
named the city - `GET /jobs/counts` returns `confirmed` and `company_only`
side by side and never adds them together. They stay in Pune results, and
`GET /jobs?location=confirmed|company_only` narrows to either group.
Matching treats them as a partial location match only, with lower
confidence.

The model is asked **only** when code finds nothing (a page that puts its
roles in an image, say), inside the `jobs` AI budget, and everything it
returns goes through the same word-for-word check before it is kept.

## Job matching

`POST /matching/run` scores the open jobs a user can see against their own
profile and preferences, and saves the result in `job_matches` with the
reasons behind it. **A score says how well a posting lines up with a profile.
It is not a chance of being selected**, and it is labelled that way in the API
(`score_meaning`) and on every screen that shows one.

### What counts as the profile

Only items the user **confirmed or entered themselves**
(`review_status = 'confirmed'` or `source = 'user'`). If a profile has nothing
confirmed but has items waiting for review, the run stops with 409 and asks
them to review it first, rather than scoring against text they have not
checked.

Nothing about a person reaches a score: name, gender, age, photo, religion,
caste, marital status and the institution attended are never read into the
profile and never embedded. A degree and field of study are read, because a
posting may genuinely require them. Two profiles identical in ability score
the same whatever their personal details - there is a test for exactly that.

### The pipeline

1. **Filter on facts** - status, location, work mode and job type. Only what a
   posting actually states can rule it out; silence never does.
2. **Shortlist** - the remaining jobs are ranked by skill overlap and by how
   close the work is, using embeddings.
3. **Read requirements** - required skills, preferred skills, years of
   experience and education, each with the words from the posting it came
   from. Code reads every posting; the **model is asked only for shortlisted
   jobs**, inside the `jobs` AI budget, and the answer is cached in
   `job_requirements` by the hash of the description, so the same posting is
   never read twice however many users it is scored for. Anything the model
   returns whose quote is not in the posting word for word is dropped.
4. **Score in code** - no model decides a score.

### Embeddings

`BAAI/bge-small-en-v1.5` (**MIT licence**, so commercial use is allowed; 384
dimensions, ~67 MB) runs locally through `fastembed` (Apache-2.0) as ONNX, so
nothing is sent anywhere to be embedded and no AI budget is spent. The model
name and version are saved in `embedding_models` and on every vector, so a
model change is told apart from a text change and vectors from different
models are never compared. Jobs and profiles are re-embedded **only when their
text changes**, which is checked with a content hash. Vectors live in
`pgvector` columns with an HNSW cosine index.

### Role families

Every posting is put in one family - AI/ML, data, backend, frontend, full
stack, mobile, QA, DevOps, support, design, product, sales, marketing, HR,
finance, operations or other. Code reads the family from a clear title
(`backend/app/matching/roles.py`, about two thirds of real titles); the rest
go to the model **as titles only**, in batches, and the answer is cached in
`role_families` by the title wording, so each wording is classified once for
everybody. A title nothing can place is marked `unknown`, never guessed.

The user's saved roles are read with the same rules, so "Backend Developer"
on a profile and in a posting land in the same family.

### The score

Weights are config (`MATCHING_WEIGHT_*`), not code:

| Part | Weight | What it compares |
| --- | --- | --- |
| Required skills | 35 | What the posting requires against the skills on the profile |
| Role | 15 | The posting's family against the families the user asked for |
| Semantic similarity | 15 | How close the work is to what the profile describes |
| Experience | 15 | The years it asks for against the user's stated level |
| Location and work mode | 15 | Where it is against where they want to work |
| Education and job type | 5 | The degree it asks for, and full-time against internship |

Within the skills part, what a posting **requires** carries
`MATCHING_REQUIRED_SKILL_SHARE` (0.8) and what it merely prefers carries the
rest, so a required skill always counts for more than a preferred one. A
skill the fixed vocabulary does not know still counts, matched against the
user's own wording.

Each part stores its reason and the evidence it used - a profile item id, a
quote from the posting, or both - so every claim can be traced back.

### Missing information

A part that **cannot be judged** is left out of the score instead of being
counted as zero, listed in `missing_information` as *not mentioned*, and
lowers the confidence (`high` / `medium` / `low` follows how much of the
weight could be judged). A job is never marked down for what its posting
failed to say. Two caps keep that from being gamed, and both are written into
`missing_information` rather than applied quietly:

* A posting that never says what skills it wants cannot pass
  `MATCHING_UNKNOWN_REQUIREMENTS_CAP` (55) - its largest part could not be
  judged at all.
* A clear experience gap (`MATCHING_EXPERIENCE_GAP_YEARS`, 2 years or more
  beyond what the user has) holds the score to
  `MATCHING_EXPERIENCE_MISMATCH_CAP` (45) however well the rest fits, so a
  fresher never sees a five-year role as a strong match.

### Related skills are not the same skills

A requirement is met only by the skill itself. A skill in the same family -
React against Vue, PostgreSQL against MySQL, Tally against QuickBooks - is
reported under `related_skills` with the skills the user actually has, earns
**nothing** toward the score, and is shown as "related, not the same".

### Jobs with no stated location

`location_match` is stored beside the score:

| value | meaning |
| --- | --- |
| `confirmed` | the posting named a location the user wants |
| `company_only` | the city came from the company record; the posting said nothing |
| `none` | the job is somewhere the user did not ask for |
| `unknown` | neither side said enough |

A `company_only` job scores **half** the location part, never full, reads
"Pune company, job location not mentioned", and drops a confidence step, so it
can never reach high confidence.

### What is recommended

Recommending is stricter than searching (`backend/app/matching/recommend.py`,
`GET /matching/recommended`):

* **Only the families the user asked for.** Related families are allowed but
  ranked below exact ones; an unrelated family is never recommended, though
  it can still be found through ordinary job search.
* **No senior role for someone who asked for fresher work.**
* **Nothing is padded.** If three jobs earn a place, three are shown and the
  response says so.
* **A posting that does not say what it wants** goes to a separate
  "Not enough details" list rather than into the recommendations.
* **Missing information can never buy a higher place.** Ranking subtracts a
  penalty for low confidence (10 points) and for a related rather than exact
  family (5), so a thinly-evidenced job has to be genuinely much better before
  it outranks a well-evidenced one.
* **With no saved roles, nothing is recommended**: the response asks the user
  to add the roles they want instead of guessing.

### Reading the level from a title

A posting with no stated years can still name its level in its own title.
"Senior" and "Sr." are read as about 5 years, "Lead" and "Manager" 7,
"Principal", "Staff" and "Architect" 8, "Head of", "Director" and "VP" 10,
"II" 3 and "III"/"IV" 5. Because a title is weaker evidence than a stated
count, it only holds a score down when the gap is at least
`MATCHING_TITLE_LEVEL_GAP_YEARS` (3 years); a smaller gap scores as a step up.
So the same "Senior Data Analyst" is a gap for someone with two years and
only a step up for someone with four.

### Keeping scores fresh

Database triggers put a user on `match_queue` when their profile items, their
preferences, or the shared jobs change; the background worker drains it
(`MatchRefreshTask`). A change to the jobs queues only users who have
something to match on. Matches are private to one user by RLS, and every
query in the service repeats the user id because the service role bypasses RLS.

### Where matches are shown

The **Matches** page lists them with the score, confidence, matched, missing
and related skills, each reason and what the posting did not say. The
**Dashboard** shows the top few as "Recommended for you", and the **Jobs**
page can sort by best match, filter by a minimum match score, and hide jobs
marked **not interested**. Marking a job not interested hides it everywhere
until it is undone.

## Tailored resumes, cover letters and answers

`POST /documents` builds a draft from one job and the profile details the user
has **confirmed or entered themselves**. The original resume is never touched,
and nothing can be downloaded until the user has approved it.

### What the model may and may not do

The model may choose which items matter for the job, order them, and reword
them. It may not add. Every line it returns names the profile item it came
from, and `backend/app/documents/verify.py` checks the line against that
item's own words and rejects it if it:

* claims a skill the profile does not support,
* uses a number, percentage, amount or mark that is not in the source item,
* names a company, product or certification that is not in it, or
* claims a span of experience the item does not say - in digits or in words
  ("five years").

A rejected line is not repaired or softened. The model is asked once more,
and if that attempt also fails the item's **own wording** is used instead. The
rejections are kept on the document and shown to the user with their reasons.

Facts are never left to the model: names, companies, job titles, dates,
degrees and marks are copied from the profile item by code, and those lines
cannot be edited. Skills, education and certifications are always on the
resume - a model may reword a degree, not leave it off.

### What is never sent, and never guessed

The person's **email, phone and address never go to the model**; they are
added by code at the end. The job posting is given between markers and treated
as data - an instruction hidden in a posting changes nothing, because any line
that acts on it fails the same check.

Salary, notice period, relocation, a start date, and why the person wants the
job are **asked of the user**, never written for them. Skills the job asks for
that the profile lacks are shown to the user and never written into the
document.

A cover letter may also name the role and the company from the posting itself,
because those are facts about the job rather than claims about the person.

### Versions and files

Each document is its own row and its own pair of files. `POST
/documents/{id}/approve` writes a **DOCX** (python-docx, MIT) and a **PDF**
(ReportLab, BSD 3-clause) - one column, ordinary paragraphs, selectable text,
with headings kept with the line that follows and long text wrapping onto more
pages. Editing a document takes back its approval and deletes the files, so
what is downloaded is always what was approved. Files live in a private
`documents` bucket under the user's own folder, and every row is theirs by RLS.

### Applying

For a company with an official hiring address, the document carries a **draft
email** the user can copy or open in their own mail app. Nothing is ever sent
from the app, and there is no bulk option.

Documents spend the **user** AI budget. When it is gone the request is refused
with a message saying so, and the profile is left untouched.

## Application tracker

Ten statuses: saved, preparing, ready to apply, applied, assessment,
interview, offer, selected, rejected, withdrawn. An application can be added
from a job, from a company, or typed in by hand (a hand-written one needs at
least a role title). **One application per job**: a second attempt is refused.

When an application is added, the job **as it reads at that moment** is copied
onto the row, so the record still makes sense after the posting closes,
changes or is deleted. The exact resume and cover letter version used can be
linked, and only this user's own documents can be linked.

Notes, applied date, deadline, interview time and the next follow-up date are
all kept. **Dates are handled in Indian time**: an interview at 19:00 UTC is
00:30 the next day in India, and "due today" means today where the user is.

Every status change is written to `application_events` by a database trigger,
so it is recorded whoever makes the change. The user can read that history but
has no policy to change or delete it; it goes when the application or the
account goes.

**Opening an apply link never marks a job as applied.** It asks: "Did you
apply?", with a button for yes and one for not yet.

The page has a list view and a board view with search and status filters, and
both work on a narrow screen. The Dashboard shows the counts, interviews in
the next week and follow-ups due, with overdue ones first.

## Chat assistant

`POST /chat/messages` (or `/chat/messages/stream` for progress as it happens)
runs one controlled assistant over a fixed set of tools, with a hard step
limit. The provider's tool calling was checked first and is supported, so
tools are used rather than structured output.

Every tool is a thin wrapper over the **same service a page uses** - matching,
discovery, documents, applications, preferences - so a change made in chat
shows on the pages and the other way round. Even the LinkedIn links come from
the helper the Jobs page uses: the tool returns the parameters and the card
builds the link.

### What it can do

| Tool | Asks first? |
| --- | --- |
| search jobs, show matches, explain a score, find companies with their official contacts, LinkedIn links, show applications, show preferences | no - reading is free |
| start company discovery, prepare a resume or cover letter, add or move an application, change job preferences | **yes** |

A tool that changes something or spends AI money is **never run when the model
asks for it**. It is written to `chat_actions` with a plain description of what
will happen, and runs only when the user presses the button. The row is
claimed before it runs, so pressing twice does it once, and another user
cannot confirm it.

### What it cannot do

* **Invent anything.** Jobs, companies, addresses, links, scores and counts are
  rendered as cards from the rows a tool returned. The model's words sit above
  them. When a tool finds nothing, the answer says so.
* **Act as someone else.** No tool takes a user id; it comes from the token.
* **Be steered by a posting.** Job, company and resume text reaches the model
  only inside a tool result, labelled as one. A tool runs only when the model
  asks for it in the tool-call field, which text cannot reach - so an
  instruction hidden in a posting changes nothing.
* **Run away.** One tool per step, at most `CHAT_MAX_STEPS` steps, and the
  conversation sent to the model is bounded.

Chats are private by RLS, deletable one at a time or all at once, and nothing
of their content is logged. Email, phone and address are never sent to the
model. Chat spends the **user** AI budget and has its own daily message limit;
when either runs out, or the model times out or cannot be reached, the answer
says so plainly and the rest of the app keeps working.

## Testing

Tests run against a **separate, throwaway Supabase stack** (project
`hiring-test`, API 54421, database 54422) with its own database, storage and
auth users. The dev stack on 54321 and any cloud project are off limits:

```bash
powershell -File scripts/start-test-db.ps1        # start it (add -Reset to wipe test data)
```

The suite **refuses to start** if it is pointed anywhere else. It checks both
the address (must be a local test port, never 54321/54322, never a cloud
host) and the database itself, which must contain the `test_database_marker`
row that `start-test-db.ps1` writes. Dev and cloud databases have no such
marker, so a mistake stops the run instead of changing real data
(`tests/test_test_database_guard.py`). If the test stack is not running, the
tests that need a database are skipped, never silently pointed at dev.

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
  deletion, no-LLM mode, logs), `test_discovery_local` (saving companies and
  contacts, duplicates, daily search/AI limits, weekly recheck, worker
  status/retry/stuck runs, Companies API filters, RLS).
- No services needed, discovery: `test_discovery` (blocked IPs, redirects,
  DNS rebinding, robots.txt, rate/size/time limits, CAPTCHA/login pages,
  reading fixture sites in `tests/fixtures/web`, malicious page text, Tavily
  client failures, and telling real employers apart from directories, job
  portals, property marketplaces, city guides and lodging).
- Browser (`frontend/e2e`): login, wrong password vs unknown email, refresh,
  logout, private page without login, the full Profile page flow, the
  Companies page (contacts with sources, filters, "size not confirmed") and
  the Jobs page (search, filters, details, apply link, save, LinkedIn
  links, private pasted job). `mobile.spec.ts` loads Companies, Jobs and
  Profile at 375px with deliberately long names, emails and URLs and fails
  if anything is wider than the screen.
- Jobs: `test_jobs` (no services: Greenhouse/Lever/Ashby/schema.org
  parsing from `tests/fixtures/ats`, API failures, robots.txt, city and
  remote-India rules, fresher/internship evidence) and `test_jobs_local`
  (saving, duplicates, closing only after a successful fetch, failed
  fetches, gone/blocked boards, daily refresh, finding boards, Jobs API,
  saved jobs, private pasted jobs never fetched, RLS).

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
