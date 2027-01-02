import { test, expect } from "@playwright/test";
import { attachConsole, login } from "./helpers";

test("projects: grid renders, create, settings behind the menu, delete", async ({ page }) => {
  const errors = attachConsole(page);
  await login(page);
  await page.goto("/projects", { waitUntil: "domcontentloaded" });

  await expect(page.getByRole("heading", { name: "Projects" })).toBeVisible();
  // at least one existing card
  await expect(page.getByRole("button", { name: "More actions" }).first()).toBeVisible({ timeout: 20_000 });
  const before = await page.getByRole("button", { name: "More actions" }).count();
  expect(before).toBeGreaterThanOrEqual(1);

  // create project
  const name = `E2E Project ${Date.now()}`;
  await page.getByRole("button", { name: /New project/i }).first().click();
  await expect(page.getByRole("heading", { name: "New project" })).toBeVisible();
  await page.locator('input[required]').first().fill(name);
  // the modal's Name input is first required; submit
  await page.getByRole("button", { name: "Create", exact: true }).click();

  // lands in the project: chat in the middle, the rest behind the three dots
  await expect(page.getByPlaceholder("Ask anything about this project...")).toBeVisible({ timeout: 20_000 });
  await page.getByRole("button", { name: "Project menu" }).click();
  await page.getByRole("menuitem", { name: "Memory" }).click();
  await expect(page.getByRole("button", { name: /Add to memory/i })).toBeVisible({ timeout: 20_000 });

  // back to projects and delete created project
  await page.goto("/projects", { waitUntil: "domcontentloaded" });
  const card = page.getByTestId("project-card").filter({ hasText: name }).first();
  await expect(card).toBeVisible({ timeout: 20_000 });
  await card.getByRole("button", { name: "More actions" }).click();
  // menu delete (scoped to the card's own menu)
  await card.getByRole("menuitem", { name: "Delete" }).click();
  // confirm inside the modal dialog
  await page.getByRole("dialog").getByRole("button", { name: "Delete" }).click();

  // ensure card gone
  await expect(page.getByText(name)).toBeHidden({ timeout: 20_000 });

  await page.waitForTimeout(1000);
  expect(errors, errors.join("\n")).toEqual([]);
});
