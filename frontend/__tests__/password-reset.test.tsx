import { fireEvent, render, screen } from "@testing-library/react";
import ForgotPasswordPage from "@/app/forgot-password/page";
import ResetPasswordPage from "@/app/reset-password/page";
import { ApiError, requestPasswordReset, resetPassword } from "@/lib/api";
import { isPublicRoute } from "@/lib/publicRoutes";

vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  requestPasswordReset: vi.fn(),
  resetPassword: vi.fn(),
}));

const ask = () => {
  render(<ForgotPasswordPage />);
  fireEvent.change(screen.getByLabelText("Email"), { target: { value: "ada@example.com" } });
  fireEvent.click(screen.getByRole("button", { name: "Send me a link" }));
};

describe("password reset", () => {
  it("is open to people who aren't signed in", () => {
    expect(isPublicRoute("/forgot-password") && isPublicRoute("/reset-password")).toBe(true);
  });

  it("only promises an email when the server can send one", async () => {
    (requestPasswordReset as any).mockResolvedValueOnce({ email_enabled: false });
    ask();
    expect(await screen.findByText(/someone from our team will email it/)).toBeInTheDocument();
  });

  it("points to the inbox when the email was sent", async () => {
    (requestPasswordReset as any).mockResolvedValueOnce({ email_enabled: true });
    ask();
    expect(await screen.findByText("Check your email")).toBeInTheDocument();
  });

  it("changes the password, and explains a dead link", async () => {
    window.location.hash = "#token=abc";
    render(<ResetPasswordPage />);
    const type = (a: string, b: string) => {
      fireEvent.change(screen.getByLabelText("New password"), { target: { value: a } });
      fireEvent.change(screen.getByLabelText("New password again"), { target: { value: b } });
      fireEvent.click(screen.getByRole("button", { name: "Change password" }));
    };
    type("new-password", "different");
    expect(screen.getByRole("alert")).toHaveTextContent("don't match");
    expect(resetPassword).not.toHaveBeenCalled();
    (resetPassword as any).mockRejectedValueOnce(new ApiError("Invalid or expired reset token", 400));
    type("new-password", "new-password");
    expect(await screen.findByText("Ask for a new link")).toHaveAttribute("href", "/forgot-password");
    expect(resetPassword).toHaveBeenCalledWith("abc", "new-password");
  });
});
