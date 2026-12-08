import { render, screen } from "@testing-library/react";
import AppShell from "@/components/layout/AppShell";

vi.mock("next/navigation", () => ({
  usePathname: () => "/",
}));

describe("public route shell", () => {
  it("renders a bare shell without sidebar on public routes", () => {
    render(<AppShell><div>public page content</div></AppShell>);
    expect(screen.getByText("public page content")).toBeInTheDocument();
    expect(screen.queryByText("New task")).not.toBeInTheDocument();
    expect(screen.queryByPlaceholderText("Search…")).not.toBeInTheDocument();
  });
});
