import { expect, test } from "@playwright/test";
import { localSupabase } from "./local-supabase";

// Matching against LOCAL Supabase. A profile, job preferences and two
// fictional jobs are seeded with the service key: one whose posting states
// Pune, one whose posting states no location at all. Both are removed after.
const local = localSupabase();
const PASSWORD = "Match-Test-Pass-7!";
const stamp = Date.now();
const email = `e2e-match-${stamp}@example.test`;
const SLUG = `e2ematch${stamp}`;
const COMPANY = `Matchco E2E ${stamp}`;
const DESCRIPTION =
  "We are hiring a backend developer for our Pune team. You will build REST APIs with Python and " +
  "FastAPI, use PostgreSQL, and write tests. Freshers are welcome to apply; we will train you on " +
  "Docker over your first months in the role.";
let userId = "";
let boardId = "";

const headers = {
  apikey: local.serviceRoleKey,
  Authorization: `Bearer ${local.serviceRoleKey}`,
  "Content-Type": "application/json",
  Prefer: "return=representation",
};

async function rest(method: string, path: string, body?: unknown) {
  const response = await fetch(`${local.apiUrl}/rest/v1/${path}`, {
    method, headers, body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) throw new Error(`${method} ${path} failed: ${response.status} ${await response.text()}`);
  return response.status === 204 ? null : response.json();
}

function job(n: number, extra: Record<string, unknown>) {
  const now = new Date().toISOString();
  return {
    source: "schema_org", external_id: `${SLUG}:${n}`, board_id: boardId, company_name: COMPANY,
    status: "open", title: `Backend Developer ${stamp}`, description: DESCRIPTION,
    cities: ["pune"], experience_level: "fresher", experience_evidence: "Freshers are welcome",
    employment_type: "full_time", job_url: `https://matchco.test/careers#${n}`,
    apply_url: `https://matchco.test/careers#${n}`, source_url: "https://matchco.test/careers",
    last_checked_at: now, first_seen_at: now, posted_at: now, locations: [], is_remote: false, ...extra,
  };
}

test.beforeAll(async () => {
  const user = await fetch(`${local.apiUrl}/auth/v1/admin/users`, {
    method: "POST", headers, body: JSON.stringify({ email, password: PASSWORD, email_confirm: true }),
  });
  userId = (await user.json()).id;
  boardId = (await rest("POST", "job_boards", { ats_type: "schema_org", slug: SLUG, found_via: "company_site" }))[0].id;

  await rest("POST", "profile_items", ["Python", "FastAPI", "PostgreSQL", "Docker"].map((name) => ({
    user_id: userId, category: "skill", data: { name },
    source: "user", verified_status: "user_entered", review_status: "confirmed",
    confirmed_at: new Date().toISOString(),
  })));
  await rest("POST", "job_preferences", {
    user_id: userId, roles: ["Backend Developer"], locations: ["Pune"],
    work_modes: ["onsite"], job_types: ["full_time"], experience_level: "fresher",
  });
  // 1: the posting states Pune. 2: the posting states nothing, so the city
  // comes from the company record only.
  await rest("POST", "jobs", job(1, { location: "Pune, India", locations: ["Pune, India"], location_confirmed: true }));
  await rest("POST", "jobs", job(2, { title: `Backend Developer No Location ${stamp}`, location: null, location_confirmed: false }));
});

test.afterAll(async () => {
  await rest("DELETE", `job_matches?user_id=eq.${userId}`);
  await rest("DELETE", `jobs?board_id=eq.${boardId}`);
  await rest("DELETE", `job_boards?id=eq.${boardId}`);
  if (userId) await fetch(`${local.apiUrl}/auth/v1/admin/users/${userId}`, { method: "DELETE", headers });
});

test("scoring shows why, and a job with no stated location is only a partial match", async ({ page }) => {
  await page.goto("/matches");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Matches", level: 1 })).toBeVisible();

  await page.getByRole("button", { name: "Score jobs now" }).click();
  // A real run: it loads the local embedding model and embeds any job it
  // has not seen, so it is given room rather than hurried.
  await expect(page.getByText(/Scored \d+ of \d+ open jobs/)).toBeVisible({ timeout: 90_000 });

  const cards = page.getByTestId("match-card");
  const stated = cards.filter({ hasText: `Backend Developer ${stamp}` }).first();
  const unstated = cards.filter({ hasText: `Backend Developer No Location ${stamp}` }).first();
  await expect(stated).toBeVisible();
  await expect(unstated).toBeVisible();

  // The stated job: high confidence, and the reasons name real skills with
  // the words from the posting they were asked for in.
  await expect(stated).toContainText("high confidence");
  await stated.getByRole("button", { name: "Why this score" }).click();
  await expect(stated).toContainText("Skills it asks for");
  await expect(stated).toContainText("Python");
  await expect(stated).toContainText("Where each matched skill comes from");
  await expect(stated).toContainText("This job is in pune, where you asked.");
  // The score is never presented as a chance of being selected.
  await expect(stated).toContainText("not a chance of being selected");

  // The job with no stated location: labelled, partial, and never high.
  await expect(unstated.getByTestId("match-location-unconfirmed"))
    .toHaveText("Pune company, job location not mentioned");
  await expect(unstated).not.toContainText("high confidence");
  await unstated.getByRole("button", { name: "Why this score" }).click();
  await expect(unstated).toContainText("Pune company, job location not mentioned");
  await expect(unstated).toContainText("Not mentioned in this posting");
  await expect(unstated).toContainText("50%");

  // Not interested hides it, and the choice can be undone.
  await unstated.getByRole("button", { name: "Not interested" }).click();
  await expect(cards.filter({ hasText: `Backend Developer No Location ${stamp}` })).toHaveCount(0);
  await page.getByLabel("Include jobs marked not interested").check();
  await expect(cards.filter({ hasText: `Backend Developer No Location ${stamp}` })).toHaveCount(1);

  // Filtering to company-city-only matches keeps the stated one out.
  await page.getByLabel("Location").selectOption("company_only");
  await page.getByLabel("Include jobs marked not interested").uncheck();
  await page.getByLabel("Include jobs marked not interested").check();
  await expect(cards.filter({ hasText: `Backend Developer No Location ${stamp}` })).toHaveCount(1);
  await expect(cards.filter({ hasText: `Backend Developer ${stamp} ` })).toHaveCount(0);
});
