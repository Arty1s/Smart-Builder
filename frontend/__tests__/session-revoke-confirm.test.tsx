import { render, screen, fireEvent, within } from "@testing-library/react";
import SettingsPage from "@/app/settings/page";
import { api } from "@/lib/api";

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
      if (path === "/auth/sessions") {
        return Promise.resolve([
          {
            id: 7,
            session_id: "sess-7",
            user_agent: "Mozilla/5.0 (Windows NT 10.0) Chrome/120",
            ip: "192.0.2.7",
            last_seen_at: "2026-12-10T10:00:00Z",
          },
        ]);
      }
      return Promise.resolve([]);
    }),
    post: vi.fn().mockResolvedValue({}),
    put: vi.fn().mockResolvedValue({}),
    delete: vi.fn().mockResolvedValue({}),
  },
}));

describe("session revoke", () => {
  it("asks for confirmation before revoking one session", async () => {
    render(<SettingsPage />);
    fireEvent.click(screen.getByRole("button", { name: "Security" }));
    expect(await screen.findByText(/192\.0\.2\.7/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Revoke" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("Revoke this session?")).toBeInTheDocument();
    expect(api.delete).not.toHaveBeenCalled();

    fireEvent.click(within(dialog).getByRole("button", { name: "Revoke" }));
    expect(api.delete).toHaveBeenCalledWith("/auth/sessions/7");
  });
});
