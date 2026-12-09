import { render, screen } from "@testing-library/react";
import fs from "node:fs";
import path from "node:path";
import Tabs from "@/components/ui/Tabs";
import Dialog from "@/components/ui/Dialog";
import EvidenceBadge from "@/components/efficiency/EvidenceBadge";

describe("ui polish", () => {
  it("Tabs renders tablist with aria-selected", () => {
    render(<Tabs tabs={[{ id: "a", label: "A" }, { id: "b", label: "B" }]} value="a" onChange={() => {}} />);
    expect(screen.getByRole("tablist")).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "A" })).toHaveAttribute("aria-selected", "true");
  });

  it("Dialog renders dialog role with aria-labelledby", () => {
    render(<Dialog open title="Hello" onClose={() => {}}>Body</Dialog>);
    expect(screen.getByRole("dialog")).toHaveAttribute("aria-labelledby", "dialog-title");
  });

  it("EvidenceBadge renders legend levels", () => {
    render(<EvidenceBadge evidence="MEASURED" />);
    expect(screen.getByText("MEASURED")).toBeInTheDocument();
  });

  it("no alert( in owned pages", () => {
    const root = path.resolve(__dirname, "..");
    const owned = [
      "app/admin/page.tsx",
      "app/settings/page.tsx",
      "app/models/page.tsx",
      "app/pricing/page.tsx",
      "app/faq/page.tsx",
      "app/page.tsx",
    ];
    for (const rel of owned) {
      const src = fs.readFileSync(path.join(root, rel), "utf8");
      expect(src).not.toMatch(/\balert\(/);
    }
  });
});