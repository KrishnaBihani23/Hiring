import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { localSupabase, REPO_ROOT } from "./local-supabase";

// Runs against the real frontend + backend + LOCAL Supabase, with a local
// fake OpenAI-compatible server standing in for the AI (see playwright.config.ts).
const local = localSupabase();
const PASSWORD = "Profile-Test-Pass-7!";
const email = `e2e-profile-${Date.now()}@example.test`;
let userId = "";
let files: Record<string, string> = {};

async function admin(method: string, urlPath: string, body?: unknown) {
  const response = await fetch(`${local.apiUrl}/auth/v1/admin${urlPath}`, {
    method,
    headers: { apikey: local.serviceRoleKey, Authorization: `Bearer ${local.serviceRoleKey}`, "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) throw new Error(`admin ${method} failed: ${response.status}`);
  return response.status === 204 ? null : response.json();
}

function makeSampleFiles(): Record<string, string> {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "hiring-e2e-"));
  const python = path.join(REPO_ROOT, "backend", ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
  const script = `
import sys, pathlib
from tests import sample_files as s
out = pathlib.Path(sys.argv[1])
name, data = s.sample_resume_file("fresher_pdf"); (out / "fresher.pdf").write_bytes(data)
lines = [l.replace("8.6/10", "8.9/10") for l in s.SAMPLE_RESUMES["fresher_pdf"]]
(out / "updated.pdf").write_bytes(s.pdf_from_lines(lines))
(out / "scan.pdf").write_bytes(s.scanned_pdf())
(out / "fake.pdf").write_bytes(s.PNG_BYTES)
`;
  execFileSync(python, ["-c", script, dir], { cwd: path.join(REPO_ROOT, "backend") });
  return {
    fresher: path.join(dir, "fresher.pdf"),
    updated: path.join(dir, "updated.pdf"),
    scan: path.join(dir, "scan.pdf"),
    fake: path.join(dir, "fake.pdf"),
  };
}

test.beforeAll(async () => {
  files = makeSampleFiles();
  userId = (await admin("POST", "/users", { email, password: PASSWORD, email_confirm: true })).id;
});

test.afterAll(async () => {
  if (userId) await admin("DELETE", `/users/${userId}`);
});

async function signIn(page: Page) {
  await page.goto("/profile");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Profile", level: 1 })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Resumes", exact: true })).toBeVisible();
}

async function uploadFile(page: Page, file: string) {
  await page.getByLabel("Resume file").setInputFiles(file);
  const consent = page.getByLabel(/I agree that my resume text/);
  if (!(await consent.isChecked())) await consent.check();
  await page.getByRole("button", { name: "Upload", exact: true }).click();
}

test.describe.configure({ mode: "serial" });

test("consent is required before upload, and bad files show a clear error", async ({ page }) => {
  await signIn(page);
  const upload = page.getByRole("button", { name: "Upload", exact: true });
  await page.getByLabel("Resume file").setInputFiles(files.fresher);
  await expect(upload).toBeDisabled();
  await expect(page.getByText("Tick the box above to upload.")).toBeVisible();

  await uploadFile(page, files.fake);
  await expect(page.getByRole("alert")).toContainText("isn't a real PDF or Word");
  await expect(page.getByText("No resumes yet")).toBeVisible();
});

test("upload, progress, review, edit, delete and confirm", async ({ page }) => {
  await signIn(page);
  await uploadFile(page, files.fresher);
  const row = page.getByTestId("resume-row").first();
  await expect(row).toContainText("fresher.pdf");
  await expect(row).toContainText("Ready for your review", { timeout: 30_000 });

  const review = page.locator("section", { has: page.getByRole("heading", { name: "Review what we found" }) });
  await expect(review).toBeVisible();
  await expect(review.getByText('From your resume: "Python, Java, SQL, React, Git"').first()).toBeVisible();
  // The email address was found by code; it is offered, never sent to the AI.
  await expect(row.getByRole("button", { name: "Use email ananya.rao.sample@example.com" })).toBeVisible();

  // Edit one item.
  const gitCard = review.locator("li", { hasText: /^Git/ }).first();
  await gitCard.getByRole("button", { name: "Edit" }).click();
  await review.getByLabel("Skill *").fill("Git and GitHub");
  await review.getByRole("button", { name: "Save" }).click();
  await expect(review.locator("li", { hasText: "Git and GitHub" })).toContainText("Edited by you");

  // Delete one item that is still waiting for review (no confirmation needed).
  await review.locator("li", { hasText: /^SQL/ }).getByRole("button", { name: "Delete" }).click();
  await expect(review.locator("li", { hasText: /^SQL/ })).toHaveCount(0);

  // Confirm one, then the rest.
  await review.locator("li", { hasText: /^Java/ }).getByRole("button", { name: "Confirm" }).click();
  await review.getByRole("button", { name: /Confirm all \d+ new item/ }).click();
  await expect(page.getByRole("heading", { name: "Review what we found" })).toHaveCount(0);
  await expect(row).toContainText("Done");

  const profileItems = page.locator("section", { has: page.getByRole("heading", { name: "Your profile details" }) });
  await expect(profileItems.getByText("Sample Institute of Technology, Pune - B.Tech")).toBeVisible();
  await expect(profileItems.locator("li", { hasText: "Git and GitHub" })).toContainText("Edited by you");
  await expect(profileItems.locator("li", { hasText: "AWS Certified Cloud Practitioner" })).toContainText("Found in resume");
  await expect(profileItems.locator("li", { hasText: /^SQL/ })).toHaveCount(0);
});

test("use contact details from the resume and edit basic details", async ({ page }) => {
  await signIn(page);
  await page.getByRole("button", { name: "Use email ananya.rao.sample@example.com" }).click();
  await page.getByRole("button", { name: "Use phone +91 98765 43210" }).click();
  await expect(page.getByLabel("Contact email", { exact: true })).toHaveValue("ananya.rao.sample@example.com");
  await page.getByLabel("Full name", { exact: true }).fill("Ananya Rao");
  await page.getByRole("button", { name: "Save details" }).click();
  await expect(page.getByText("Saved.")).toBeVisible();
  await page.reload();
  await expect(page.getByLabel("Full name", { exact: true })).toHaveValue("Ananya Rao");
  await expect(page.getByLabel("Phone", { exact: true })).toHaveValue("+91 98765 43210");
});

test("add an item manually; deleting a confirmed item asks first", async ({ page }) => {
  await signIn(page);
  const items = page.locator("section", { has: page.getByRole("heading", { name: "Your profile details" }) });
  await items.getByRole("button", { name: "Add skill" }).click();
  await items.getByLabel("Skill *").fill("Public speaking");
  await items.getByRole("button", { name: "Add skill", exact: true }).click();
  const card = items.locator("li", { hasText: "Public speaking" });
  await expect(card).toContainText("Added by you");

  page.once("dialog", (dialog) => void dialog.dismiss());
  await card.getByRole("button", { name: "Delete" }).click();
  await expect(card).toBeVisible();

  page.once("dialog", (dialog) => void dialog.accept());
  await card.getByRole("button", { name: "Delete" }).click();
  await expect(card).toHaveCount(0);
});

test("a new resume never overwrites confirmed details; differences are shown", async ({ page }) => {
  test.setTimeout(90_000);
  await signIn(page);
  await uploadFile(page, files.updated);
  const newRow = page.getByTestId("resume-row").filter({ hasText: "updated.pdf" });
  await expect(newRow).toContainText("Ready for your review", { timeout: 30_000 });

  const changed = page.getByTestId("changed-item").first();
  await expect(changed).toContainText("In your profile now");
  await expect(changed).toContainText("In the new resume");
  await expect(changed.locator("div", { hasText: "In your profile now" }).last()).toContainText("8.6/10");
  await expect(changed.locator("div", { hasText: "In the new resume" }).last()).toContainText("8.9/10");
  await changed.getByRole("button", { name: "Keep current" }).click();

  // Duplicates of confirmed items are offered as skips, not silently merged.
  const skips = page.getByRole("button", { name: "Skip duplicate" });
  for (let n = await skips.count(); n > 0; n = await skips.count()) {
    await skips.first().click();
    await expect(skips).toHaveCount(n - 1);
  }
  const confirmAll = page.getByRole("button", { name: /Confirm all \d+ new item/ });
  if (await confirmAll.count()) await confirmAll.click();
  await expect(newRow).toContainText("Done");

  const items = page.locator("section", { has: page.getByRole("heading", { name: "Your profile details" }) });
  await expect(items.getByText("Sample Institute of Technology, Pune - B.Tech")).toBeVisible();
  await expect(items.getByText("8.6/10")).toBeVisible();
  await expect(items.getByText("8.9/10")).toHaveCount(0);
});

test("job preferences are saved", async ({ page }) => {
  await signIn(page);
  await page.getByLabel("Roles you want").fill("Backend Developer, Data Analyst");
  await page.getByLabel("Preferred locations").fill("Pune, Remote");
  await page.getByRole("button", { name: "Remote", exact: true }).click();
  await page.getByRole("button", { name: "Internship", exact: true }).click();
  await page.getByLabel("Experience level").selectOption("fresher");
  await page.getByLabel("Expected salary from (₹)").fill("400000");
  await page.getByLabel("to (₹)").fill("300000");
  await page.getByRole("button", { name: "Save preferences" }).click();
  await expect(page.getByText("Minimum salary can't be more than maximum.")).toBeVisible();
  await page.getByLabel("to (₹)").fill("700000");
  await page.getByRole("button", { name: "Save preferences" }).click();
  await expect(page.getByText("Preferences saved.")).toBeVisible();

  await page.reload();
  await expect(page.getByLabel("Roles you want")).toHaveValue("Backend Developer, Data Analyst");
  await expect(page.getByRole("button", { name: "Remote", exact: true })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByLabel("Experience level")).toHaveValue("fresher");
  await expect(page.getByLabel("to (₹)")).toHaveValue("700000");
});

test("a scanned PDF shows a clear message", async ({ page }) => {
  await signIn(page);
  await uploadFile(page, files.scan);
  const row = page.getByTestId("resume-row").filter({ hasText: "scan.pdf" });
  await expect(row).toContainText("Could not be processed", { timeout: 30_000 });
  await expect(row).toContainText("scanned image");
  await expect(row).toContainText("add your details manually");
  await expect(row.getByRole("button", { name: "Try again" })).toHaveCount(0);
});

test("deleting a resume with confirmed items asks twice and removes its data", async ({ page }) => {
  await signIn(page);
  const row = page.getByTestId("resume-row").filter({ hasText: "fresher.pdf" });
  const dialogs: string[] = [];
  page.on("dialog", (dialog) => {
    dialogs.push(dialog.message());
    void dialog.accept();
  });
  await row.getByRole("button", { name: "Delete resume" }).click();
  await expect(row).toHaveCount(0);
  expect(dialogs[0]).toContain("Delete");
  expect(dialogs[1]).toMatch(/confirmed \d+ item/);

  const items = page.locator("section", { has: page.getByRole("heading", { name: "Your profile details" }) });
  await expect(items.getByText("AWS Certified Cloud Practitioner")).toHaveCount(0);
  await expect(items.getByText("Sample Institute of Technology, Pune - B.Tech")).toHaveCount(0);
});
