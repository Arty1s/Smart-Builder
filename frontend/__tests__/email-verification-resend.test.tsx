import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import SettingsPage from "@/app/settings/page";
import VerifyEmailPage from "@/app/verify-email/page";

const post = vi.fn();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
}));

vi.mock("@/lib/auth", () => ({
  useAuth: () => ({
    user: { id: 1, email: "a@b.com", is_admin: false, organization_id: 1, is_verified: false },
    loading: false,
    logout: vi.fn(),
    refresh: vi.fn().mockResolvedValue(null),
  }),
}));

vi.mock("@/lib/api", () => ({
  api: {
    get: vi.fn().mockResolvedValue([]),
    post: (...args: unknown[]) => post(...args),
    put: vi.fn().mockResolvedValue({}),
    delete: vi.fn().mockResolvedValue({}),
  },
  confirmEmailVerification: (token: string) => post("/auth/email-verification/confirm", { token }),
}));

describe("email verification resend", () => {
  beforeEach(() => {
    post.mockReset();
    window.location.hash = "";
  });

  it("calls resend endpoint and reports when the email was sent", async () => {
    post.mockResolvedValue({ status: "ok", sent: true, email_enabled: true, message: "Verification email sent" });
    render(<SettingsPage />);
    fireEvent.click(screen.getByText("Security"));
    fireEvent.click(screen.getByRole("button", { name: /resend email/i }));
    await waitFor(() => expect(post).toHaveBeenCalledWith("/auth/email-verification/request"));
    expect(await screen.findByText(/verification email sent/i)).toBeInTheDocument();
  });

  it("reports when email sending is not configured", async () => {
    post.mockResolvedValue({ status: "ok", sent: false, email_enabled: false, message: "Email sending is not configured on this server" });
    render(<SettingsPage />);
    fireEvent.click(screen.getByText("Security"));
    fireEvent.click(screen.getByRole("button", { name: /resend email/i }));
    expect(await screen.findByText(/email sending is not configured/i)).toBeInTheDocument();
  });

  it("verify-email page confirms the token from the URL fragment", async () => {
    window.location.hash = "#token=verify-token-123";
    post.mockResolvedValue({ status: "ok", verified: true });
    render(<VerifyEmailPage />);
    await waitFor(() => expect(post).toHaveBeenCalledWith("/auth/email-verification/confirm", { token: "verify-token-123" }));
    expect(await screen.findByText(/email verified/i)).toBeInTheDocument();
  });
});
