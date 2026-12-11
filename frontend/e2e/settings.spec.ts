import { test, expect } from "@playwright/test";
import { attachConsole, login } from "./helpers";

test("settings: sections, create API key, one-time secret dialog", async ({ page }) => {
  const errors = attachConsole(page);
  await login(page);
  await page.goto("/settings", { waitUntil: "domcontentloaded" });

  for (const section of ["Security", "API keys", "Billing"]) {
    await page.getByRole("button", { name: section }).click();
    await expect(page.getByRole("button", { name: section })).toBeVisible();
  }

  // create API key
  await page.getByRole("button", { name: "API keys" }).click();
  await page.getByLabel("Key name").fill(`e2e-key-${Date.now()}`);
  await page.getByRole("button", { name: "Create key" }).click();

  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible({ timeout: 20_000 });
  await expect(dialog.getByRole("button", { name: "Copy" })).toBeVisible();
  await dialog.getByRole("button", { name: "Done" }).click();
  await expect(dialog).toBeHidden({ timeout: 10_000 });

  await page.waitForTimeout(1000);
  expect(errors, errors.join("\n")).toEqual([]);
});
