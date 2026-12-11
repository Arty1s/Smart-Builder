import { test, expect } from "@playwright/test";
import { attachConsole, login } from "./helpers";

test("billing: test-mode banner and provisional plan cards", async ({ page }) => {
  const errors = attachConsole(page);
  await login(page);
  await page.goto("/settings", { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(2000);
  await page.getByRole("button", { name: "Billing" }).click();
  await expect(page.getByText(/Test mode . no real charges/i)).toBeVisible({ timeout: 20_000 });
  await expect(page.getByText("Provisional").first()).toBeVisible({ timeout: 20_000 });

  await page.waitForTimeout(1000);
  expect(errors, errors.join("\n")).toEqual([]);
});
