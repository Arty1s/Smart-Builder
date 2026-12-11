import { test, expect } from "@playwright/test";
import { attachConsole, login } from "./helpers";

test("chat: send prompt progresses and cancel visible", async ({ page }) => {
  const errors = attachConsole(page);
  await login(page);

  const textarea = page.getByPlaceholder("Ask anything...");
  await textarea.fill("Say hello in one short sentence.");
  await page.getByRole("button", { name: "Send" }).click();

  // cancel/stop button should be visible while running
  await expect(page.getByRole("button", { name: "Stop" })).toBeVisible({ timeout: 20_000 });

  // stage text should appear
  await expect(page.getByText(/Stage:/i)).toBeVisible({ timeout: 20_000 });

  // wait for completion (stop disappears) with generous timeout
  await expect(page.getByRole("button", { name: "Stop" })).toBeHidden({ timeout: 120_000 });

  await page.waitForTimeout(1000);
  expect(errors, errors.join("\n")).toEqual([]);
});
