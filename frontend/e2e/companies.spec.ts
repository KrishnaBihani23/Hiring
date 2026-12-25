import { expect, test } from "@playwright/test";
import { localSupabase } from "./local-supabase";

// Companies page against LOCAL Supabase. Two fictional companies are seeded
// with the service key (as discovery would save them) and removed afterwards.
const local = localSupabase();
const PASSWORD = "Companies-Test-Pass-7!";
const email = `e2e-companies-${Date.now()}@example.test`;
const stamp = Date.now();
const DOMAINS = [`e2e-brightloop-${stamp}.test`, `e2e-quietgears-${stamp}.test`];
let userId = "";

const headers = {
  apikey: local.serviceRoleKey,
  Authorization: `Bearer ${local.serviceRoleKey}`,
  "Content-Type": "application/json",
  Prefer: "return=representation",
};

async function rest(method: string, path: string, body?: unknown) {
  const response = await fetch(`${local.apiUrl}/rest/v1/${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) throw new Error(`${method} ${path} failed: ${response.status} ${await response.text()}`);
  return response.status === 204 ? null : response.json();
}

test.beforeAll(async () => {
  const user = await fetch(`${local.apiUrl}/auth/v1/admin/users`, {
    method: "POST",
    headers,
    body: JSON.stringify({ email, password: PASSWORD, email_confirm: true }),
  });
  userId = (await user.json()).id;
  const now = new Date().toISOString();
  const companyRows = [
    {
      name: `Brightloop E2E ${stamp}`, domain: DOMAINS[0], website: `https://${DOMAINS[0]}/`, city: "Pune", area: "Baner",
      industry: "saas", industry_source: "ai", status: "verified", size_range: "11-50", size_verified: true,
      size_evidence: "we are a team of 45 engineers", size_source_url: `https://${DOMAINS[0]}/about-us`,
      description: "Builds route planning software for logistics teams.", careers_url: `https://${DOMAINS[0]}/careers`,
      pune_evidence_text: "Office 501, Sample Tech Park, Baner, Pune 411045", pune_evidence_url: `https://${DOMAINS[0]}/contact`,
      last_checked_at: now, last_verified_at: now,
    },
    {
      name: `QuietGears E2E ${stamp}`, domain: DOMAINS[1], website: `https://${DOMAINS[1]}/`, city: "Pune", area: "Hinjewadi",
      industry: "manufacturing", status: "verified", size_verified: false, contact_form_url: `https://${DOMAINS[1]}/contact-us`,
      pune_evidence_text: "Plot 12, Phase 2, Hinjewadi, Pune 411057", pune_evidence_url: `https://${DOMAINS[1]}/`,
      last_checked_at: now, last_verified_at: now,
    },
  ];
  const saved: { id: string }[] = [];
  for (const row of companyRows) saved.push((await rest("POST", "companies", row))[0]);
  const [bright, quiet] = saved;
  const contactRows = [
    { company_id: bright.id, contact_type: "email", purpose: "hiring", value: `careers@${DOMAINS[0]}`,
      contact_name: "Neha Joshi", source_url: `https://${DOMAINS[0]}/careers`, last_verified_at: now },
    { company_id: bright.id, contact_type: "email", purpose: "general", value: `info@${DOMAINS[0]}`,
      source_url: `https://${DOMAINS[0]}/contact`, last_verified_at: now },
    { company_id: quiet.id, contact_type: "contact_form", purpose: "general", value: `https://${DOMAINS[1]}/contact-us`,
      source_url: `https://${DOMAINS[1]}/contact-us`, last_verified_at: now },
  ];
  for (const row of contactRows) await rest("POST", "company_contacts", row);
});

test.afterAll(async () => {
  for (const domain of DOMAINS) await rest("DELETE", `companies?domain=eq.${domain}`);
  if (userId) {
    await fetch(`${local.apiUrl}/auth/v1/admin/users/${userId}`, { method: "DELETE", headers });
  }
});

test("companies show official contacts with sources, filters work, unknown size is labelled", async ({ page }) => {
  await page.goto("/companies");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Companies", level: 1 })).toBeVisible();
  await page.getByLabel("Name").fill(`E2E ${stamp}`);

  const bright = page.getByTestId("company-card").filter({ hasText: `Brightloop E2E ${stamp}` });
  const quiet = page.getByTestId("company-card").filter({ hasText: `QuietGears E2E ${stamp}` });
  await expect(bright).toBeVisible();
  await expect(quiet).toBeVisible();

  await expect(bright.getByRole("link", { name: `careers@${DOMAINS[0]}` })).toHaveAttribute("href", `mailto:careers@${DOMAINS[0]}`);
  await expect(bright).toContainText("(Neha Joshi)");
  await expect(bright).toContainText("11-50 employees");
  await expect(bright.getByRole("link", { name: "Careers page" })).toHaveAttribute("href", `https://${DOMAINS[0]}/careers`);
  await expect(bright.getByRole("link", { name: "source" }).first()).toHaveAttribute("href", /https:\/\/e2e-brightloop/);
  await expect(bright).toContainText("Last checked");
  await expect(bright).toContainText("0 open jobs");

  // No HR email: the page says so and offers the contact form instead.
  await expect(quiet).toContainText("size not confirmed");
  await expect(quiet).toContainText("No HR email published on their website.");
  await expect(quiet.getByRole("link", { name: "Contact form" })).toHaveAttribute("href", `https://${DOMAINS[1]}/contact-us`);

  await page.getByLabel("Area").selectOption("Baner");
  await expect(bright).toBeVisible();
  await expect(quiet).toHaveCount(0);
  await page.getByLabel("Area").selectOption("");
  await page.getByLabel("Size").selectOption("unconfirmed");
  await expect(quiet).toBeVisible();
  await expect(bright).toHaveCount(0);
  await page.getByLabel("Size").selectOption("");
  await page.getByLabel("Has an HR email").check();
  await expect(bright).toBeVisible();
  await expect(quiet).toHaveCount(0);

  // Few results: the "find more" panel appears; search is not configured in tests.
  await expect(page.getByRole("heading", { name: "Find more companies" })).toBeVisible();
  await expect(page.getByText("Company search is not set up yet")).toBeVisible();
});
