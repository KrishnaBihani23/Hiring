import { expect, test } from "@playwright/test";
import { localSupabase } from "./local-supabase";

// The chat assistant against LOCAL Supabase, with the fake LLM server
// (tests/fake_llm_server.py) standing in for the real model: it picks a tool
// by keyword exactly as a real model would, with no network call. This
// proves the real wiring - the page, the backend, the tool, the confirmation
// gate and the card rendering - independently of what a real model answers.
const local = localSupabase();
const PASSWORD = "Chat-Test-Pass-7!";
const stamp = Date.now();
const email = `e2e-chat-${stamp}@example.test`;
const SLUG = `e2echat${stamp}`;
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
    company_name: `Chatco ${stamp}`, title: `Backend Developer ${stamp}`,
    status: "open", cities: ["pune"], location: "Pune, India",
    job_url: `https://job-boards.greenhouse.io/${SLUG}/jobs/1`,
    apply_url: `https://job-boards.greenhouse.io/${SLUG}/jobs/1`,
    experience_level: "fresher", experience_evidence: "Freshers welcome",
    description: "Freshers welcome.", locations: [], is_remote: false,
    last_checked_at: now, first_seen_at: now, posted_at: now,
  }))[0].id;
});

test.afterAll(async () => {
  if (userId) {
    await rest("DELETE", `applications?user_id=eq.${userId}`);
    await rest("DELETE", `chats?user_id=eq.${userId}`);
  }
  if (boardId) {
    await rest("DELETE", `jobs?board_id=eq.${boardId}`);
    await rest("DELETE", `job_boards?id=eq.${boardId}`);
  }
  if (userId) await fetch(`${local.apiUrl}/auth/v1/admin/users/${userId}`, { method: "DELETE", headers });
});

test("searching finds a real job, shown as a card built from the database", async ({ page }) => {
  await page.goto("/chat");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Chat", level: 1 })).toBeVisible();

  await page.getByLabel("Message").fill(`find Backend Developer ${stamp} jobs`);
  await page.getByRole("button", { name: "Send" }).click();

  const jobCard = page.getByTestId("chat-job-card").filter({ hasText: `Backend Developer ${stamp}` });
  await expect(jobCard).toBeVisible({ timeout: 30_000 });
  await expect(jobCard).toContainText(`Chatco ${stamp}`);
  // The link is a real one built from the row, not text the model wrote.
  await expect(jobCard.getByRole("link", { name: "Open the posting" }))
    .toHaveAttribute("href", `https://job-boards.greenhouse.io/${SLUG}/jobs/1`);
});

test("a change waits for confirmation, and is private + deletable", async ({ page }) => {
  await page.goto("/chat");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Chat", level: 1 })).toBeVisible();

  await page.getByLabel("Message").fill(`mark job ${jobId} as applied`);
  await page.getByRole("button", { name: "Send" }).click();

  const confirm = page.getByTestId("chat-confirm");
  await expect(confirm).toBeVisible({ timeout: 30_000 });
  await expect(confirm).toContainText("applied");

  // Nothing has happened yet.
  expect(await rest("GET", `applications?user_id=eq.${userId}&job_id=eq.${jobId}`)).toEqual([]);

  await confirm.getByRole("button", { name: "Yes, do it" }).click();
  await expect(confirm).toHaveCount(0);
  const rows = await rest("GET", `applications?user_id=eq.${userId}&job_id=eq.${jobId}`);
  expect(rows).toHaveLength(1);
  expect(rows[0].status).toBe("applied");

  // The chat is listed, and can be deleted (its history and action with it).
  const before = await rest("GET", `chats?user_id=eq.${userId}`);
  await expect(page.getByTestId("chat-list").getByRole("button").first()).toBeVisible();
  page.on("dialog", (dialog) => dialog.accept());
  await page.getByRole("button", { name: /Delete chat/ }).first().click();
  await expect
    .poll(async () => (await rest("GET", `chats?user_id=eq.${userId}`)).length)
    .toBe(before.length - 1);
});
