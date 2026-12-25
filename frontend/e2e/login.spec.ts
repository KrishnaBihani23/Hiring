import { expect, test, type Page } from "@playwright/test";
import { localSupabase } from "./local-supabase";

const local = localSupabase();
const PASSWORD = "Correct-Horse-9!";
const email = `e2e-${Date.now()}@example.test`;
let userId = "";

async function admin(method: string, path: string, body?: unknown) {
  const response = await fetch(`${local.apiUrl}/auth/v1/admin${path}`, {
    method,
    headers: {
      apikey: local.serviceRoleKey,
      Authorization: `Bearer ${local.serviceRoleKey}`,
      "Content-Type": "application/json",
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) throw new Error(`admin ${method} ${path} failed: ${response.status}`);
  return response.status === 204 ? null : response.json();
}

test.beforeAll(async () => {
  // Users are created by an admin, never through a public sign-up form.
  const user = await admin("POST", "/users", { email, password: PASSWORD, email_confirm: true });
  userId = user.id;
});

test.afterAll(async () => {
  if (userId) await admin("DELETE", `/users/${userId}`);
});

async function signIn(page: Page, address: string, password: string) {
  await page.getByLabel("Email").fill(address);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
}

test("there is no sign-up form and the Google button is hidden by default", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
  await expect(page.getByText(/sign up|create account|register/i)).toHaveCount(0);
  await expect(page.getByRole("button", { name: /google/i })).toHaveCount(0);
});

test("public sign-up is disabled on local Supabase", async () => {
  const response = await fetch(`${local.apiUrl}/auth/v1/signup`, {
    method: "POST",
    headers: { apikey: local.anonKey, "Content-Type": "application/json" },
    body: JSON.stringify({ email: `nobody-${Date.now()}@example.test`, password: PASSWORD }),
  });
  expect(response.status).toBeGreaterThanOrEqual(400);
});

test("opening a private page without login shows the login form, not the page", async ({ page }) => {
  await page.goto("/profile");
  await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Sign out" })).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Profile" })).toHaveCount(0);
});

test("wrong password and unknown email show the same message", async ({ page }) => {
  await page.goto("/");
  await signIn(page, email, "wrong-password-123");
  const alert = page.getByRole("alert");
  await expect(alert).toHaveText("Email or password is incorrect.");
  const wrongPasswordMessage = await alert.textContent();

  await signIn(page, `no-such-user-${Date.now()}@example.test`, "wrong-password-123");
  await expect(alert).toHaveText("Email or password is incorrect.");
  expect(await alert.textContent()).toBe(wrongPasswordMessage);
  await expect(page.getByRole("button", { name: "Sign out" })).toHaveCount(0);
});

test("correct login, page refresh keeps the session, logout ends it", async ({ page }) => {
  await page.goto("/profile");
  await signIn(page, email, PASSWORD);

  // Lands on the page that was asked for, and the backend accepted the token.
  await expect(page.getByRole("button", { name: "Sign out" }).first()).toBeVisible();
  await expect(page).toHaveURL(/\/profile$/);
  await expect(page.getByRole("heading", { name: "Profile", level: 1 })).toBeVisible();
  await page.waitForLoadState("networkidle");
  await expect(page.getByText(/Could not load|API error|Something went wrong/)).toHaveCount(0);

  await page.goto("/");
  await page.waitForLoadState("networkidle");
  await expect(page.getByText(/Could not load|API error|Something went wrong/)).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Dashboard", level: 1 })).toBeVisible();

  await page.reload();
  await expect(page.getByRole("heading", { name: "Dashboard", level: 1 })).toBeVisible();
  await expect(page.getByRole("button", { name: "Sign in" })).toHaveCount(0);

  await page.getByRole("button", { name: "Sign out" }).first().click();
  await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();

  // After logout a refresh must not bring the session back.
  await page.reload();
  await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
  await page.goto("/applications");
  await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
  const stored = await page.evaluate(() => Object.keys(localStorage).filter((k) => k.includes("auth-token")));
  expect(stored).toEqual([]);
});
