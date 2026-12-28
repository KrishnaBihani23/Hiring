import { expect, test } from "@playwright/test";
import { localSupabase } from "./local-supabase";

// Companies, Jobs and Profile at phone width. Long names, email addresses and
// URLs are seeded on purpose: unbreakable strings are what pushes a card wider
// than the screen. Nothing may scroll sideways.
const local = localSupabase();
const PASSWORD = "Mobile-Test-Pass-7!";
const email = `e2e-mobile-${Date.now()}@example.test`;
const stamp = Date.now();
const DOMAIN = `e2e-mobile-a-very-long-company-domain-name-${stamp}.test`;
const SLUG = `e2emobile${stamp}`;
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

test.use({ viewport: { width: 375, height: 812 } });

test.beforeAll(async () => {
  const user = await fetch(`${local.apiUrl}/auth/v1/admin/users`, {
    method: "POST", headers, body: JSON.stringify({ email, password: PASSWORD, email_confirm: true }),
  });
  userId = (await user.json()).id;
  const now = new Date().toISOString();
  const company = (await rest("POST", "companies", {
    name: `Brightloop Industrial Automation and Analytics Private Limited ${stamp}`,
    domain: DOMAIN, website: `https://${DOMAIN}/`, city: "Pune", area: "Hinjewadi",
    industry: "manufacturing", industry_source: "ai", status: "verified",
    size_range: "11-50", size_verified: true, size_evidence: "we are a team of 45 engineers",
    size_source_url: `https://${DOMAIN}/about-us`,
    description: "Builds route planning software for logistics teams across India.",
    careers_url: `https://${DOMAIN}/careers/open-positions-and-graduate-programmes-2026`,
    pune_evidence_text: "Plot 12, Phase 2, Hinjewadi, Pune 411057",
    pune_evidence_url: `https://${DOMAIN}/contact`, last_checked_at: now, last_verified_at: now,
  }))[0];
  await rest("POST", "company_contacts", {
    company_id: company.id, contact_type: "email", purpose: "hiring",
    value: `talent.acquisition.freshers@${DOMAIN}`, contact_name: "Neha Joshi",
    source_url: `https://${DOMAIN}/careers/open-positions-and-graduate-programmes-2026`, last_verified_at: now,
  });
  // Profile content, so the Profile page is measured with real items on it.
  for (const item of [
    { category: "project", data: { name: `Campus Placement Portal for Engineering Colleges ${stamp}`,
        technologies: ["Python", "FastAPI", "PostgreSQL", "React", "TypeScript", "Tailwind CSS"],
        link: `https://github.example.test/${stamp}/campus-placement-portal-for-engineering-colleges` } },
    { category: "education", data: { institution: "Savitribai Phule Pune University, College of Engineering",
        degree: "B.E. Computer Engineering", start_date: "2022", end_date: "2026" } },
  ]) {
    await rest("POST", "profile_items", {
      user_id: userId, category: item.category, data: item.data,
      source: "user", verified_status: "user_entered", review_status: "confirmed", confirmed_at: now,
    });
  }
  boardId = (await rest("POST", "job_boards", { ats_type: "greenhouse", slug: SLUG, found_via: "web_search" }))[0].id;
  await rest("POST", "jobs", {
    source: "greenhouse", external_id: `${SLUG}:1`, board_id: boardId,
    company_name: `Brightloop Industrial Automation and Analytics Private Limited ${stamp}`,
    title: `Graduate Engineer Trainee - Embedded Systems and Firmware Development ${stamp}`,
    status: "open", cities: ["pune"], location: "Hinjewadi, Pune, Maharashtra, India",
    job_url: `https://job-boards.greenhouse.io/${SLUG}/jobs/a-very-long-greenhouse-job-identifier-1234567890`,
    apply_url: `https://job-boards.greenhouse.io/${SLUG}/jobs/a-very-long-greenhouse-job-identifier-1234567890`,
    experience_level: "fresher", experience_evidence: "We welcome freshers from the 2026 batch",
    description: "We welcome freshers from the 2026 batch.", locations: [], is_remote: false,
    last_checked_at: now, first_seen_at: now, posted_at: now,
  });
  // A tracked application with a long title and company, for the tracker's
  // list and board views.
  await rest("POST", "applications", {
    user_id: userId, source: "manual", status: "interview",
    job_title: `Senior Graduate Engineer Trainee - Embedded Systems and Firmware Development Programme ${stamp}`,
    company_name: `Brightloop Industrial Automation and Analytics Private Limited ${stamp}`,
    job_snapshot: { entered_by_user: true },
    interview_at: new Date(Date.now() + 2 * 86400000).toISOString(),
  });
});

test.afterAll(async () => {
  if (userId) {
    await rest("DELETE", `profile_items?user_id=eq.${userId}`);
    await rest("DELETE", `applications?user_id=eq.${userId}`);
  }
  if (boardId) {
    await rest("DELETE", `jobs?board_id=eq.${boardId}`);
    await rest("DELETE", `job_boards?id=eq.${boardId}`);
  }
  await rest("DELETE", `companies?domain=eq.${DOMAIN}`);
  if (userId) await fetch(`${local.apiUrl}/auth/v1/admin/users/${userId}`, { method: "DELETE", headers });
});

/** Elements that stick out past the right edge of the screen.
 *
 * `ignoreInside` names a container that is allowed to hold its own
 * horizontally-scrolling content (the Applications board view, say): a
 * child of THAT container sticking out past the viewport is the point of it
 * scrolling, not a bug. The container's own box must still fit, and
 * everything outside it must still fit too.
 */
async function overflowing(page: import("@playwright/test").Page, ignoreInside?: string) {
  return page.evaluate((scrollableSelector) => {
    const width = document.documentElement.clientWidth;
    const scrollable = scrollableSelector ? document.querySelector(scrollableSelector) : null;
    const bad: string[] = [];
    for (const el of Array.from(document.body.querySelectorAll("*"))) {
      if (scrollable && scrollable !== el && scrollable.contains(el)) continue;
      const box = el.getBoundingClientRect();
      if (box.width === 0 || box.height === 0) continue;
      if (box.right > width + 1 || box.left < -1) {
        const tag = el.tagName.toLowerCase();
        const cls = (el.getAttribute("class") ?? "").slice(0, 60);
        bad.push(`${tag}.${cls} right=${Math.round(box.right)} (screen ${width})`);
      }
    }
    return {
      scrollWidth: document.documentElement.scrollWidth,
      clientWidth: width,
      elements: bad.slice(0, 8),
    };
  }, ignoreInside);
}

for (const [name, path] of [["Companies", "/companies"], ["Jobs", "/jobs"], ["Profile", "/profile"],
                            ["Matches", "/matches"], ["Applications", "/applications"]] as const) {
  test(`${name} page fits a 375px screen`, async ({ page }) => {
    await page.goto(path);
    if (await page.getByLabel("Email").isVisible().catch(() => false)) {
      await page.getByLabel("Email").fill(email);
      await page.getByLabel("Password").fill(PASSWORD);
      await page.getByRole("button", { name: "Sign in" }).click();
    }
    await expect(page.getByRole("heading", { name, level: 1 })).toBeVisible();
    // The long seeded values must really be on the page, or this proves nothing.
    if (path === "/jobs") {
      // Scope to the seeded card: real jobs may also be listed here.
      const seeded = page.getByTestId("job-card").filter({ hasText: `Graduate Engineer Trainee` }).first();
      await expect(seeded).toBeVisible();
      await expect(seeded.getByRole("link", { name: "Apply on the original site" })).toBeVisible();
    }
    if (path === "/companies") {
      await expect(page.getByRole("link", { name: `talent.acquisition.freshers@${DOMAIN}` })).toBeVisible();
    }
    if (path === "/matches") {
      // Score the seeded job, so a real match card is on the screen to measure.
      // This user has no skills or preferences saved, so almost nothing can be
      // judged and the scores are low: show every score, not just 40 and up.
      await page.getByLabel("Minimum score").selectOption("0");
      await page.getByRole("button", { name: "Score jobs now" }).click();
      // A real run: it loads the local embedding model and embeds any job it
      // has not seen, so it is given room rather than hurried.
      await expect(page.getByText(/Scored \d+ of \d+ open jobs/)).toBeVisible({ timeout: 90_000 });
      await expect(page.getByTestId("match-card").first()).toBeVisible();
      await page.getByTestId("match-card").first().getByRole("button", { name: "Why this score" }).click();
    }
    if (path === "/profile") {
      // Wait for the real page: "Loading..." has nothing to measure.
      await expect(page.getByRole("heading", { name: "Your profile details" })).toBeVisible();
      await expect(page.getByText("Campus Placement Portal")).toBeVisible();
    }
    if (path === "/applications") {
      await expect(page.getByTestId("application-list")).toBeVisible();
      const card = page.getByTestId("application-card").filter({ hasText: "Senior Graduate Engineer Trainee" });
      await expect(card.first()).toBeVisible();
    }
    if (process.env.SHOT_DIR) await page.screenshot({ path: `${process.env.SHOT_DIR}/${name}.png`, fullPage: true });

    const result = await overflowing(page);
    expect(result.elements, `elements wider than the screen:\n${result.elements.join("\n")}`).toEqual([]);
    expect(result.scrollWidth).toBeLessThanOrEqual(result.clientWidth + 1);
  });
}

test("Applications board view fits a 375px screen (scrolls its own columns, not the page)", async ({ page }) => {
  await page.goto("/applications");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Applications", level: 1 })).toBeVisible();

  await page.getByLabel("View").selectOption("board");
  const board = page.getByTestId("application-board");
  await expect(board).toBeVisible();
  await expect(board.getByTestId("application-card").filter({ hasText: "Senior Graduate Engineer Trainee" }))
    .toBeVisible();

  // The board's own columns scroll sideways inside it - that is the whole
  // point of them, so a column sticking out past the viewport is expected
  // and is excluded here. Everything else on the page, including the board's
  // own wrapper box, must still fit the screen without it.
  const result = await overflowing(page, '[data-testid="application-board"]');
  expect(result.elements, `elements wider than the screen:\n${result.elements.join("\n")}`).toEqual([]);
});
