import { render, screen, fireEvent } from "@testing-library/react";
import SettingsPage from "@/app/settings/page";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
}));

vi.mock("@/lib/auth", () => ({
  useAuth: () => ({ user: { id: 1, email: "a@b.com", is_admin: true, organization_id: 1 }, loading: false, logout: vi.fn() }),
}));

vi.mock("@/lib/api", () => ({
  api: {
    get: vi.fn().mockResolvedValue([]),
    post: vi.fn().mockResolvedValue({}),
    put: vi.fn().mockResolvedValue({}),
    delete: vi.fn().mockResolvedValue({}),
  },
}));

describe("settings gaps", () => {
  it("shows gap notes", async () => {
    render(<SettingsPage />);
    // navigate to Security
    const secBtn = screen.getByText("Security");
    fireEvent.click(secBtn);
    expect(screen.getByText(/not exposed/i)).toBeInTheDocument();
    // Team
    fireEvent.click(screen.getByText("Team"));
    expect(screen.getByText(/Invites endpoint not exposed/i)).toBeInTheDocument();
    expect(screen.getByText(/read-only/i)).toBeInTheDocument();
  });
});
