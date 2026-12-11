import { test, expect } from "@playwright/test";
import { attachConsole, login } from "./helpers";

test("auth: login lands on /chat, sidebar visible, no console errors", async ({ page }) => {
  const errors = attachConsole(page);
  await login(page);
  await expect(page).toHaveURL(/\/chat$/);
  await expect(page.locator("aside")).toBeVisible();
  await page.waitForTimeout(1500);
  expect(errors, errors.join("\n")).toEqual([]);
});
