import { expect, test, type Page } from "@playwright/test";

async function startDemo(page: Page) {
  await page.goto("/sign-in");
  await page.getByRole("button", { name: "Try Interactive Demo" }).click();
  await expect(page.getByText("Demo Mode", { exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Good morning, Alex" })).toBeVisible();
}

test("protects workspace routes and offers an onboarding and exit flow", async ({ page }) => {
  await page.goto("/subscriptions?renewals=1");
  await expect(page).toHaveURL(/^http:\/\/127\.0\.0\.1:3100\/sign-in\?redirect_url=/);
  await expect(page.getByRole("heading", { name: "Welcome to Untangle AI" })).toBeVisible();
  expect(new URL(page.url()).searchParams.get("redirect_url")).toBe("/subscriptions?renewals=1");
  expect((await page.request.get("/api/v1/subscriptions")).status()).toBe(401);
  await page.getByRole("button", { name: "Try Interactive Demo" }).click();
  await expect(page.getByRole("link", { name: "Create your own account" })).toBeVisible();
  await page.getByRole("button", { name: "Exit Demo" }).click();
  await expect(page).toHaveURL(/\/sign-in$/);
  expect((await page.request.get("/api/v1/subscriptions")).status()).toBe(401);
});

test("creates, edits and deletes a subscription with durable updates", async ({ page }) => {
  await startDemo(page);
  await expect(page.getByRole("heading", { name: "Good morning, Alex" })).toBeVisible();
  await page.getByRole("button", { name: "Add subscription" }).click();
  const form = page.getByRole("dialog", { name: "Add subscription" });
  await form.getByRole("button", { name: "Add subscription" }).click();
  await expect(form.getByText("Enter a provider name.")).toBeVisible();
  await form.getByLabel("Provider name").fill("Echo Journal");
  await form.getByLabel("Plan name").fill("Reader Plus");
  await form.getByLabel("Amount").fill("7.50");
  await form.getByLabel("Next billing date").fill("2030-05-08");
  await form.getByRole("button", { name: "Add subscription" }).click();
  await expect(form).toBeHidden();
  await expect(page.getByRole("heading", { name: "Monthly spend" }).locator("..").locator("..")).toContainText("£90.46");

  await page.getByRole("link", { name: "Subscriptions", exact: true }).click();
  await page.getByRole("textbox", { name: "Search subscriptions" }).fill("Reader Plus");
  await expect(page.getByRole("row", { name: /Echo Journal/ })).toBeVisible();
  await page.getByRole("button", { name: "Edit Echo Journal" }).click();
  const edit = page.getByRole("dialog", { name: "Edit subscription" });
  await edit.getByLabel("Plan name").fill("Annual Reader");
  await edit.getByLabel("Billing cycle").selectOption("yearly");
  await edit.getByLabel("Amount").fill("48");
  await edit.getByRole("button", { name: "Save changes" }).click();
  await expect(edit).toBeHidden();

  await page.reload();
  await page.getByRole("textbox", { name: "Search subscriptions" }).fill("Annual Reader");
  const row = page.getByRole("row", { name: /Echo Journal/ });
  await expect(row.getByText("£4.00 / mo")).toBeVisible();
  await row.getByRole("button", { name: "Delete Echo Journal" }).click();
  await page.getByRole("dialog", { name: "Delete subscription?" }).getByRole("button", { name: "Delete subscription" }).click();
  await expect(page.getByRole("heading", { name: "No matching subscriptions" })).toBeVisible();

  await page.getByRole("link", { name: "Activity", exact: true }).click();
  await page.getByLabel("Filter activity by type").selectOption("deleted");
  await expect(page.getByText("Echo Journal")).toBeVisible();
});

test("pauses for simulated login and approval before verifying cancellation", async ({ page }) => {
  await startDemo(page);
  await page.getByRole("link", { name: "Subscriptions", exact: true }).click();
  await page.getByRole("link", { name: "View Streamline", exact: true }).click();
  await page.getByRole("button", { name: "Cancel with Untangle" }).click();
  const setup = page.getByRole("dialog", { name: "Cancel with Untangle" });
  await setup.getByLabel("Demo scenario").selectOption("login");
  await setup.getByRole("button", { name: "Start simulation" }).click();
  await expect(page.getByRole("region", { name: "Simulated browser preview" })).toBeVisible();
  await expect(page.getByRole("status").filter({ hasText: "Waiting for sign-in" })).toBeVisible();

  await page.reload();
  await page.getByRole("button", { name: "Simulate login completed" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Approval needed" })).toBeVisible();
  await page.getByRole("button", { name: "Approve cancellation" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Verifying" })).toBeVisible();
  await expect(page.getByText("Simulated cancellation verified", { exact: true })).toBeVisible();
  await expect(page.getByRole("region", { name: "Simulated browser preview" })).toBeHidden();
  await expect(page.getByText("Cancelled", { exact: true })).toBeVisible();

  await page.getByRole("link", { name: "Overview", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Monthly spend" }).locator("..").locator("..")).toContainText("£66.97");
  await page.getByRole("link", { name: "Savings", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Simulated avoided charges" }).locator("..").locator("..")).toContainText("£191.88");
});

test("keeps the workspace open on provider failure and allows retry or exit", async ({ page }) => {
  await startDemo(page);
  await page.getByRole("link", { name: "Subscriptions", exact: true }).click();
  await page.getByRole("link", { name: "Cancel Soundwave with Untangle", exact: true }).click();
  const start = page.getByRole("dialog", { name: "Cancel with Untangle" });
  await start.getByLabel("Demo scenario").selectOption("error");
  await start.getByRole("button", { name: "Start simulation" }).click();
  await expect(page.getByRole("heading", { name: "Something went wrong" })).toBeVisible();
  await page.getByRole("button", { name: "Retry", exact: true }).click();
  await expect(start.getByLabel("Demo scenario")).toHaveValue("standard");
  await start.getByRole("button", { name: "Go back" }).click();
  await page.getByRole("button", { name: "Exit workspace" }).click();
  await expect(page.getByRole("heading", { name: "Soundwave" })).toBeVisible();
  await expect(page.getByText("Active", { exact: true })).toBeVisible();
});

test("opens mobile navigation and changes the subscription view", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await startDemo(page);
  await page.getByRole("button", { name: "Open navigation" }).click();
  await page.getByRole("dialog").getByRole("link", { name: "Subscriptions" }).click();
  await page.getByRole("button", { name: "Table view" }).click();
  await expect(page.getByRole("table")).toBeVisible();
  await page.getByRole("button", { name: "Card view" }).click();
  await expect(page.getByRole("article").filter({ hasText: "Streamline" })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});


test("focuses global search and applies workspace preferences across pages", async ({ page }) => {
  await startDemo(page);
  await expect(page.getByRole("heading", { name: "Good morning, Alex" })).toBeVisible();
  await page.getByRole("button", { name: "Search workspace" }).focus();
  await page.keyboard.press("Control+k");
  const search = page.getByRole("textbox", { name: "Search provider, plan or page" });
  await expect(search).toBeFocused();
  await search.fill("Cloudnest");
  await expect(page.getByRole("dialog").getByRole("link", { name: /Cloudnest/ })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: "Search workspace" })).toBeFocused();

  await page.getByRole("link", { name: "Profile settings" }).click();
  await page.getByLabel("Default currency").selectOption("USD");
  await page.getByRole("combobox", { name: /^Appearance/ }).selectOption("dark");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.locator("html")).toHaveClass(/dark/);
  const downloadPromise = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export JSON" }).click();
  expect((await downloadPromise).suggestedFilename()).toBe("untangle-subscriptions.json");

  await page.getByRole("link", { name: "Overview", exact: true }).click();
  await expect(page.getByText("Monthly equivalent · USD")).toBeVisible();
  await expect(page.getByRole("heading", { name: "No category spending" })).toBeVisible();
  await page.getByRole("link", { name: "Profile settings" }).click();
  await page.getByRole("button", { name: "Reset demo data" }).click();
  const reset = page.getByRole("dialog", { name: "Reset demo data?" });
  await expect(reset.getByRole("button", { name: "Keep my data" })).toBeFocused();
  await reset.getByRole("button", { name: "Reset demo data" }).click();
  await expect(page.getByLabel("Default currency")).toHaveValue("GBP");
  await expect(page.locator("html")).not.toHaveClass(/dark/);
});
