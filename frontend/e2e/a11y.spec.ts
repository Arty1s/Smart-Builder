import { test, expect } from "@playwright/test";
import { attachConsole } from "./helpers";

test("a11y: keyboard login reaches inputs; Esc closes create-project dialog", async ({ page }) => {
  const errors = attachConsole(page);

  await page.goto("/login", { waitUntil: "domcontentloaded" });
  let reachedEmail = false;
  let reachedPassword = false;
  for (let i = 0; i < 25; i++) {
    await page.keyboard.press("Tab");
    const id = await page.evaluate(() => document.activeElement?.id || "");
    if (id === "email") reachedEmail = true;
    if (id === "password") reachedPassword = true;
  }
  expect(reachedEmail).toBeTruthy();
  expect(reachedPassword).toBeTruthy();

  await page.goto("/login", { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(2000);
  await page.getByLabel("Email").fill("admin@example.com");
  await page.getByLabel("Password").fill("admin123");
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForTimeout(2000);
  if (!/\/chat$/.test(page.url())) {
    await page.goto("/chat", { waitUntil: "domcontentloaded" });
  }
  await page.waitForURL(/\/chat$/, { timeout: 60000 });

  await page.goto("/projects", { waitUntil: "domcontentloaded" });
  await page.getByRole("button", { name: /New project/i }).first().click();
  await expect(page.getByRole("heading", { name: "New project" })).toBeVisible();
  await page.locator("input[required]").first().blur();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("heading", { name: "New project" })).toBeHidden({ timeout: 10_000 });

  await page.waitForTimeout(1000);
  expect(errors, errors.join("\n")).toEqual([]);
});
