import { expect, test } from "@playwright/test";
import { localSupabase } from "./local-supabase";

// Jobs page against LOCAL Supabase. A fictional board with three jobs is
// seeded with the service key (as the collector would save them) and removed.
const local = localSupabase();
const PASSWORD = "Jobs-Test-Pass-7!";
const email = `e2e-jobs-${Date.now()}@example.test`;
const stamp = Date.now();
const SLUG = `e2esample${stamp}`;
const COMPANY = `Brightloop E2E ${stamp}`;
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
    source: "greenhouse", external_id: `${SLUG}:${n}`, board_id: boardId, company_name: COMPANY, status: "open",
    job_url: `https://job-boards.greenhouse.io/${SLUG}/jobs/${n}`, apply_url: `https://job-boards.greenhouse.io/${SLUG}/jobs/${n}`,
    last_checked_at: now, first_seen_at: now, posted_at: now, locations: [], is_remote: false,
    experience_level: null, experience_evidence: null, description: null, location: null, ...extra,
  };
}

test.beforeAll(async () => {
  const user = await fetch(`${local.apiUrl}/auth/v1/admin/users`, {
    method: "POST", headers, body: JSON.stringify({ email, password: PASSWORD, email_confirm: true }),
  });
  userId = (await user.json()).id;
  boardId = (await rest("POST", "job_boards", { ats_type: "greenhouse", slug: SLUG, found_via: "web_search" }))[0].id;
  for (const row of [
    job(1, { title: `Software Engineer Intern ${stamp}`, cities: ["pune"], location: "Pune, India",
      experience_level: "internship", experience_evidence: `Software Engineer Intern ${stamp}`,
      description: "Six-month internship.\nWork with Python." }),
    job(2, { title: `Graduate Engineer Trainee ${stamp}`, cities: ["pune"], location: "Pune",
      experience_level: "fresher", experience_evidence: "We welcome freshers from the 2025 batch",
      description: "We welcome freshers from the 2025 batch." }),
    job(3, { title: `Senior Backend Engineer ${stamp}`, cities: ["bengaluru"], location: "Bengaluru",
      description: "5+ years of experience." }),
  ]) {
    await rest("POST", "jobs", row);
  }
});

test.afterAll(async () => {
  await rest("DELETE", `jobs?board_id=eq.${boardId}`);
  await rest("DELETE", `job_boards?id=eq.${boardId}`);
  if (userId) await fetch(`${local.apiUrl}/auth/v1/admin/users/${userId}`, { method: "DELETE", headers });
});

test("search, filters, details, apply link, save, LinkedIn links and a private pasted job", async ({ page }) => {
  const linkedInRequests: string[] = [];
  page.on("request", (r) => { if (r.url().includes("linkedin.com")) linkedInRequests.push(r.url()); });

  await page.goto("/jobs");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Jobs", level: 1 })).toBeVisible();

  const search = page.getByRole("textbox", { name: "Search" });
  await search.fill(String(stamp));
  const cards = page.getByTestId("job-card");
  await expect(cards).toHaveCount(3);

  await page.getByLabel("City").selectOption("pune");
  await expect(cards).toHaveCount(2);
  await page.getByLabel("Experience").selectOption("fresher");
  await expect(cards).toHaveCount(1);
  const trainee = cards.first();
  await expect(trainee).toContainText(`Graduate Engineer Trainee ${stamp}`);
  await expect(trainee).toContainText("Fresher");
  await expect(trainee).toContainText("Last checked");

  await trainee.getByRole("button", { name: "Details" }).click();
  await expect(trainee).toContainText('Marked fresher because the job says: "We welcome freshers from the 2025 batch"');
  await expect(trainee.getByRole("link", { name: "Apply on the original site" }))
    .toHaveAttribute("href", `https://job-boards.greenhouse.io/${SLUG}/jobs/2`);
  await expect(trainee.getByRole("link", { name: "Recruiters on LinkedIn" }))
    .toHaveAttribute("href", /linkedin\.com\/search\/results\/people\/\?keywords=/);

  // LinkedIn job search link is built from the role, city and filters (never opened here).
  await search.fill("backend developer");
  const linkedIn = page.getByRole("link", { name: "Search LinkedIn jobs" });
  const href = await linkedIn.getAttribute("href");
  expect(href).toContain("https://www.linkedin.com/jobs/search/?");
  const url = new URL(href!);
  expect(url.searchParams.get("keywords")).toBe("backend developer");
  expect(url.searchParams.get("location")).toBe("Pune, Maharashtra, India");
  expect(url.searchParams.get("f_E")).toBe("2");

  // Save survives a page refresh.
  await search.fill(String(stamp));
  await page.getByLabel("City").selectOption("");
  await page.getByLabel("Experience").selectOption("");
  await expect(cards).toHaveCount(3);
  const intern = cards.filter({ hasText: `Software Engineer Intern ${stamp}` });
  await intern.getByRole("button", { name: "Save" }).click();
  await expect(intern.getByRole("button", { name: "Saved ✓" })).toBeVisible();
  await page.reload();
  await page.getByRole("textbox", { name: "Search" }).fill(String(stamp));
  await page.getByLabel("Saved only").check();
  await expect(cards).toHaveCount(1);
  await expect(cards.first()).toContainText(`Software Engineer Intern ${stamp}`);
  await page.getByLabel("Saved only").uncheck();

  // A pasted job: private, shown as "Pasted by you", its link is never opened, and it can be deleted.
  await page.getByRole("button", { name: "Paste a job" }).click();
  const form = page.getByRole("form", { name: "Paste a job" });
  await form.getByLabel("Job title *").fill(`My pasted job ${stamp}`);
  await form.getByLabel("Company").fill("Sample Co");
  await form.getByLabel("Location").fill("Pune");
  await form.getByLabel("Link to the posting").fill("https://www.linkedin.com/jobs/view/1234567890");
  await form.getByLabel("Job description *").fill("Internship for students. Pasted from somewhere else.");
  await form.getByRole("button", { name: "Save job" }).click();
  const pasted = cards.filter({ hasText: `My pasted job ${stamp}` });
  await expect(pasted).toContainText("Pasted by you");
  await expect(pasted.getByRole("link", { name: "Open your link" })).toHaveAttribute("href", "https://www.linkedin.com/jobs/view/1234567890");
  page.once("dialog", (d) => void d.accept());
  await pasted.getByRole("button", { name: "Delete" }).click();
  await expect(pasted).toHaveCount(0);

  expect(linkedInRequests).toEqual([]);
});
