import { afterEach, expect, it, vi } from "vitest";
import { act } from "@testing-library/react";
import { hydrateRoot } from "react-dom/client";
import { renderToString } from "react-dom/server";
import SiteFooter from "@/components/site/SiteFooter";

afterEach(() => vi.useRealTimers());

// Pages are built once and served for months. In January 2027 the year in the footer no longer
// matched the built page, which broke every link to a page with its own styles.
it("hydrates a page that was built last year", async () => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-12-28T12:00:00Z"));
  const box = document.createElement("div");
  box.innerHTML = renderToString(<SiteFooter />);
  expect(box.textContent).toContain("2026");

  vi.setSystemTime(new Date("2027-01-02T12:00:00Z"));
  const onRecoverableError = vi.fn();
  const root = await act(async () => hydrateRoot(box, <SiteFooter />, { onRecoverableError }));
  expect(onRecoverableError).not.toHaveBeenCalled();
  await act(async () => root.unmount());
});
