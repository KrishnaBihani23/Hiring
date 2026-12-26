import { expect, test } from "@playwright/test";
import { localSupabase } from "./local-supabase";

// Tailored documents against LOCAL Supabase. A profile and one job are seeded
// with the service key; the document is built by the fake AI server, which
// only ever repeats the profile's own words.
const local = localSupabase();
const PASSWORD = "Docs-Test-Pass-7!";
const stamp = Date.now();
const email = `e2e-docs-${stamp}@example.test`;
const SLUG = `e2edocs${stamp}`;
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

  await rest("POST", "profiles", {
    user_id: userId, full_name: "Priya Sharma", phone: "+91 90000 00000", location: "Pune",
  });
  await rest("POST", "profile_items", [
    {
      user_id: userId, category: "experience", source: "user", verified_status: "user_entered",
      review_status: "confirmed", confirmed_at: now,
      data: {
        title: "Software Development Intern", organization: `Demo Fintech ${stamp}`,
        start_date: "May 2024", end_date: "July 2024",
        description: "Built REST APIs with Python and cut page load time by 30%",
      },
    },
    {
      user_id: userId, category: "skill", source: "user", verified_status: "user_entered",
      review_status: "confirmed", confirmed_at: now, data: { name: "Python" },
    },
    {
      user_id: userId, category: "education", source: "user", verified_status: "user_entered",
      review_status: "confirmed", confirmed_at: now,
      data: { institution: "Sample Institute", degree: "B.Tech", field_of_study: "Computer Science",
              grade: "8.4/10" },
    },
  ]);

  boardId = (await rest("POST", "job_boards", { ats_type: "schema_org", slug: SLUG, found_via: "company_site" }))[0].id;
  jobId = (await rest("POST", "jobs", {
    source: "schema_org", external_id: `${SLUG}:1`, board_id: boardId, status: "open",
    title: `Backend Developer ${stamp}`, company_name: `Docsco ${stamp}`,
    description: "We need a backend developer in Pune. Must have Python and PostgreSQL. " +
      "Experience building REST APIs is required. Docker is a plus.",
    cities: ["pune"], location: "Pune, India", location_confirmed: true,
    experience_level: "fresher", experience_evidence: "Freshers welcome",
    employment_type: "full_time", last_checked_at: new Date().toISOString(),
    first_seen_at: new Date().toISOString(),
  }))[0].id;
});

test.afterAll(async () => {
  await rest("DELETE", `generated_documents?user_id=eq.${userId}`);
  await rest("DELETE", `jobs?board_id=eq.${boardId}`);
  await rest("DELETE", `job_boards?id=eq.${boardId}`);
  if (userId) await fetch(`${local.apiUrl}/auth/v1/admin/users/${userId}`, { method: "DELETE", headers });
});

test("a tailored document shows its sources, needs approval, then downloads", async ({ page }) => {
  await page.goto(`/documents?job=${jobId}`);
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Documents", level: 1 })).toBeVisible();

  await page.getByRole("button", { name: "Make a tailored resume" }).click();
  const editor = page.getByTestId("document-editor");
  await expect(editor).toBeVisible({ timeout: 60_000 });

  // Contact details are added by code, and the facts come from the profile.
  await expect(editor).toContainText("Priya Sharma");
  await expect(editor).toContainText("+91 90000 00000");
  await expect(editor).toContainText(`Demo Fintech ${stamp}`);
  await expect(editor).toContainText("B.Tech");
  await expect(editor).toContainText("8.4/10");
  // Each line says where it came from.
  await expect(editor).toContainText("From your profile");

  // A skill the job wants but the profile lacks is shown, not written in.
  await expect(editor.getByTestId("missing-skills")).toContainText("PostgreSQL");
  await expect(editor.getByTestId("missing-skills")).toContainText("Add them to your profile only if you really have them");

  // Salary and the rest are asked, never guessed.
  const asks = editor.getByTestId("needs-user-input");
  await expect(asks).toContainText("What salary are you asking for?");
  await expect(asks).toContainText("How much notice do you have to give?");
  await expect(asks).toContainText("Are you willing to relocate for this job?");
  await asks.getByRole("textbox").first().fill("As per company standards");

  // Nothing can be downloaded before approval.
  await expect(editor).toContainText("Approve it to download");
  await expect(editor.getByRole("button", { name: "Download PDF" })).toHaveCount(0);

  await editor.getByRole("button", { name: "Approve for download" }).click();
  await expect(editor.getByRole("button", { name: "Download PDF" })).toBeVisible();

  const download = await Promise.all([
    page.waitForEvent("download"),
    editor.getByRole("button", { name: "Download PDF" }).click(),
  ]);
  expect(download[0].suggestedFilename()).toMatch(/\.pdf$/);

  // Editing takes approval back.
  await editor.getByRole("textbox").first().fill("Built and documented REST APIs with Python");
  await editor.getByRole("button", { name: "Save changes" }).click();
  await expect(editor).toContainText("Approve it to download");
  await expect(editor).toContainText("Written by you");

  // The version is listed, and can be deleted.
  await editor.getByRole("button", { name: "Close" }).click();
  await expect(page.getByTestId("document-row")).toHaveCount(1);
  page.on("dialog", (dialog) => dialog.accept());
  await page.getByRole("button", { name: "Delete" }).first().click();
  await expect(page.getByTestId("document-row")).toHaveCount(0);
});
