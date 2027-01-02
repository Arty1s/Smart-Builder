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
    // Resend verification is live (POST /auth/email-verification/request).
    expect(screen.getByRole("button", { name: /resend email/i })).toBeInTheDocument();
    // Team
    fireEvent.click(screen.getByText("Team"));
    expect(await screen.findByText(/No public links/i)).toBeInTheDocument();
    expect(screen.getByLabelText("Take down a shared page")).toBeInTheDocument();
    // member rows render human labels, never raw admin= flags
    expect(screen.queryByText(/admin=\s*(true|false)/i)).not.toBeInTheDocument();
  });
});
