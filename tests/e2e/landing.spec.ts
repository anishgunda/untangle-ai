import { expect, test } from "@playwright/test";

test("opens account and demo routes from the public landing page", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Take control of your subscriptions." })).toBeVisible();

  const account = page.getByRole("navigation", { name: "Account", exact: true });
  await account.getByRole("link", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/sign-in$/);
  await expect(page.getByRole("heading", { name: "Welcome to Untangle AI" })).toBeVisible();

  await page.getByRole("link", { name: "Untangle AI" }).click();
  await account.getByRole("link", { name: "Sign up" }).click();
  await expect(page).toHaveURL(/\/sign-up$/);
  await expect(page.getByRole("heading", { name: "Create your Untangle AI account" })).toBeVisible();

  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await page.getByRole("link", { name: "Try the demo", exact: true }).click();
  await expect(page).toHaveURL(/\/sign-in#interactive-demo$/);
  await expect(page.getByRole("button", { name: "Try Interactive Demo" })).toBeVisible();
});
