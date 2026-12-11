import type { Page } from "@playwright/test";

export function attachConsole(page: Page): string[] {
  const errors: string[] = [];
  page.on("console", (msg) => {
    if (msg.type() === "error") {
      const text = msg.text();
      if (text.includes("skept-owl.png") || text.includes("Failed to load resource")) return;
      errors.push(text);
    }
  });
  page.on("pageerror", (err) => {
    errors.push(`[pageerror] ${err.message}`);
  });
  return errors;
}

export async function login(
  page: Page,
  email = "admin@example.com",
  password = "admin123",
): Promise<void> {
  await page.goto("/login", { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(2000);
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForTimeout(2000);
  if (!/\/chat$/.test(page.url())) {
    await page.goto("/chat", { waitUntil: "domcontentloaded" });
  }
  await page.waitForURL(/\/chat$/, { timeout: 60000 });
}
