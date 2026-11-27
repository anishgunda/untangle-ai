import { clerk, clerkSetup } from "@clerk/testing/playwright";
import { expect, test } from "@playwright/test";

const email = process.env.CLERK_TEST_USER_EMAIL;
const enabled = Boolean(email && process.env.CLERK_SECRET_KEY && process.env.NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY);

test.describe("Clerk development instance", () => {
  test.skip(!enabled, "Configure Clerk development keys and CLERK_TEST_USER_EMAIL to run hosted auth checks.");

  test.beforeAll(async () => { await clerkSetup(); });

  test("renders Clerk sign-in and opens the intended account workspace", async ({ page }) => {
    await page.goto("/sign-in?redirect_url=%2Fsettings");
    await expect(page.getByRole("heading", { name: "Welcome to Untangle AI" })).toBeVisible();
    await expect(page.getByRole("textbox", { name: /email/i })).toBeVisible();
    await clerk.signIn({ page, emailAddress: email! });
    await page.goto("/settings");
    await expect(page.getByRole("heading", { name: "Settings" })).toBeVisible();
    await expect(page.getByText("Demo Mode", { exact: true })).toHaveCount(0);
    const response = await page.request.get("/api/v1/workspace");
    expect(response.ok()).toBe(true);
    expect((await response.json()).data.mode).toBe("account");
  });
});
