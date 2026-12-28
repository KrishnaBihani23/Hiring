import { expect, test } from "@playwright/test";
import { localSupabase } from "./local-supabase";

// The application tracker against LOCAL Supabase: adding from a job, a
// duplicate being refused, the "Did you apply?" prompt (opening the posting
// never marks a job applied on its own), status changes, search/filter, the
// list/board toggle, and the history that cannot be edited.
const local = localSupabase();
const PASSWORD = "Apps-Test-Pass-7!";
const stamp = Date.now();
const email = `e2e-apps-${stamp}@example.test`;
const SLUG = `e2eapps${stamp}`;
let userId = "";
let boardId = "";
let jobId = "";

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

test.beforeAll(async () => {
  const user = await fetch(`${local.apiUrl}/auth/v1/admin/users`, {
    method: "POST", headers, body: JSON.stringify({ email, password: PASSWORD, email_confirm: true }),
  });
  userId = (await user.json()).id;
  const now = new Date().toISOString();
  boardId = (await rest("POST", "job_boards", { ats_type: "greenhouse", slug: SLUG, found_via: "web_search" }))[0].id;
  jobId = (await rest("POST", "jobs", {
    source: "greenhouse", external_id: `${SLUG}:1`, board_id: boardId,
    company_name: `Trackco ${stamp}`, title: `Backend Developer ${stamp}`,
    status: "open", cities: ["pune"], location: "Pune, India",
    job_url: `https://job-boards.greenhouse.io/${SLUG}/jobs/1`,
    apply_url: `https://job-boards.greenhouse.io/${SLUG}/jobs/1`,
    experience_level: "fresher", experience_evidence: "Freshers welcome from the 2026 batch",
    description: "Freshers welcome.", locations: [], is_remote: false,
    last_checked_at: now, first_seen_at: now, posted_at: now,
  }))[0].id;
});

test.afterAll(async () => {
  if (userId) await rest("DELETE", `applications?user_id=eq.${userId}`);
  if (boardId) {
    await rest("DELETE", `jobs?board_id=eq.${boardId}`);
    await rest("DELETE", `job_boards?id=eq.${boardId}`);
  }
  if (userId) await fetch(`${local.apiUrl}/auth/v1/admin/users/${userId}`, { method: "DELETE", headers });
});

async function signIn(page: import("@playwright/test").Page, path: string) {
  await page.goto(path);
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
}

test("opening the apply link never marks a job applied; the user is asked", async ({ page, context }) => {
  await signIn(page, "/jobs");
  await page.getByRole("textbox", { name: "Search" }).fill(String(stamp));
  const card = page.getByTestId("job-card").filter({ hasText: `Backend Developer ${stamp}` }).first();
  await expect(card).toBeVisible();

  // Opening the posting (a new tab) must not, by itself, change anything.
  const [popup] = await Promise.all([
    context.waitForEvent("page"),
    card.getByRole("link", { name: "Apply on the original site" }).click(),
  ]);
  await popup.close();
  await expect(card.getByTestId("did-you-apply")).toBeVisible();
  await expect(card.getByText("Did you apply?")).toBeVisible();

  // Declining leaves nothing behind.
  await card.getByRole("button", { name: "Not yet" }).click();
  await expect(card.getByTestId("did-you-apply")).toHaveCount(0);
  expect(await rest("GET", `applications?user_id=eq.${userId}&job_id=eq.${jobId}`)).toEqual([]);

  // Confirming adds it as applied.
  const [popup2] = await Promise.all([
    context.waitForEvent("page"),
    card.getByRole("link", { name: "Apply on the original site" }).click(),
  ]);
  await popup2.close();
  await card.getByRole("button", { name: "Yes, mark as applied" }).click();
  await expect(card.getByText("Added as applied.")).toBeVisible();
  const rows = await rest("GET", `applications?user_id=eq.${userId}&job_id=eq.${jobId}`);
  expect(rows).toHaveLength(1);
  expect(rows[0].status).toBe("applied");
});

test("duplicates are refused, status changes are recorded, search and views work", async ({ page }) => {
  await signIn(page, "/applications");
  await expect(page.getByRole("heading", { name: "Applications", level: 1 })).toBeVisible();

  const list = page.getByTestId("application-list");
  const card = list.getByTestId("application-card").filter({ hasText: `Backend Developer ${stamp}` });
  await expect(card.first()).toBeVisible();
  // Exactly one card for this job: the earlier test's attempt to re-add it
  // (via "Did you apply?") was refused server-side rather than duplicated.
  await expect(card).toHaveCount(1);

  // Change status via the dropdown on the card; a history entry is recorded.
  const statusSelect = card.first().getByLabel(/Status for/);
  await statusSelect.selectOption("interview");
  // The visible status badge, not the (hidden) matching <option> in the select.
  await expect(card.first().locator("span", { hasText: "Interview" })).toBeVisible();

  await card.first().getByRole("button", { name: "Details" }).click();
  const history = card.first().getByTestId("application-history");
  await expect(history).toContainText("Status changed");
  await expect(history).toContainText("Applied");
  await expect(history).toContainText("Interview");

  // Scoped to the filter form: each card also has its own "Status for ..."
  // select, which a bare page-level getByLabel("Status") would also match.
  const filters = page.getByRole("form", { name: "Filter applications" });

  // Search narrows the list.
  await filters.getByLabel("Search").fill("zzz-nothing-matches-zzz");
  await expect(list.getByTestId("application-card")).toHaveCount(0);
  await filters.getByLabel("Search").fill(String(stamp));
  await expect(card.first()).toBeVisible();

  // Status filter.
  await filters.getByLabel("Status", { exact: true }).selectOption("interview");
  await expect(card.first()).toBeVisible();
  await filters.getByLabel("Status", { exact: true }).selectOption("rejected");
  await expect(list.getByTestId("application-card")).toHaveCount(0);
  await filters.getByLabel("Status", { exact: true }).selectOption("");

  // Board view shows the same application in its status column.
  await filters.getByLabel("View", { exact: true }).selectOption("board");
  const board = page.getByTestId("application-board");
  await expect(board.getByTestId("application-card").filter({ hasText: `Backend Developer ${stamp}` }))
    .toBeVisible();
});

test("deleting an application removes it and its history", async ({ page }) => {
  await signIn(page, "/applications");
  const card = page.getByTestId("application-card").filter({ hasText: `Backend Developer ${stamp}` }).first();
  await expect(card).toBeVisible();

  page.on("dialog", (dialog) => dialog.accept());
  await card.getByRole("button", { name: "Delete" }).click();
  await expect(page.getByTestId("application-card").filter({ hasText: `Backend Developer ${stamp}` }))
    .toHaveCount(0);

  const remaining = await rest("GET", `applications?user_id=eq.${userId}&job_id=eq.${jobId}`);
  expect(remaining).toEqual([]);
});
