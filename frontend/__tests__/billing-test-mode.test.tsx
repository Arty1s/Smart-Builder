import { render, screen, fireEvent } from "@testing-library/react";
import SettingsPage from "@/app/settings/page";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
}));

vi.mock("@/lib/auth", () => ({
  useAuth: () => ({
    user: { id: 1, email: "a@b.com", organization_id: 1, is_admin: false },
    loading: false,
    logout: vi.fn(),
  }),
}));

vi.mock("@/lib/api", () => ({
  api: {
    get: vi.fn().mockImplementation((path: string) => {
      if (path === "/billing/plans") {
        return Promise.resolve({
          plans: [
            { name: "Basic", plan: "basic", tier: "BASIC", price_eur: 9.99, modes: ["SINGLE"], provisional: true },
          ],
          provisional: true,
          unvalidated: true,
        });
      }
      if (path === "/billing/subscription") {
        return Promise.resolve({
          tier: "BASIC",
          status: "active",
          current_period_end: "2027-01-01T00:00:00Z",
          access_allowed: true,
          test_mode: true,
        });
      }
      if (path === "/billing/invoices") {
        return Promise.resolve({ invoices: [{ id: 3, amount_eur: 0, status: "paid" }], provisional: true });
      }
      if (path === "/billing/usage-summary") {
        return Promise.resolve({ total_tokens: 120, total_cost: 0, test_mode: true });
      }
      return Promise.resolve([]);
    }),
    post: vi.fn().mockResolvedValue({}),
    put: vi.fn().mockResolvedValue({}),
    delete: vi.fn().mockResolvedValue({}),
  },
}));

describe("Settings billing", () => {
  it("shows the test-mode banner, plans from the API and invoices", async () => {
    render(<SettingsPage />);
    fireEvent.click(screen.getByRole("button", { name: "Billing" }));
    expect(await screen.findByText(/Test mode — no real charges/i)).toBeInTheDocument();
    expect(screen.getByText("Basic")).toBeInTheDocument();
    expect(screen.getByText(/€9\.99/)).toBeInTheDocument();
    expect(screen.getAllByText(/Provisional/i).length).toBeGreaterThan(0);
    expect(screen.getByText(/Invoices/)).toBeInTheDocument();
    expect(screen.getByText("Test")).toBeInTheDocument();
    expect(screen.queryByText(/Upgrade plan/)).not.toBeInTheDocument();
  });
});
