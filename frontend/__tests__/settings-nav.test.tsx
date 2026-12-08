import { render, screen, fireEvent } from "@testing-library/react";
import SettingsPage from "@/app/settings/page";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
}));

vi.mock("@/lib/auth", () => ({
  useAuth: () => ({ user: { id: 1, email: "a@b.com", is_admin: false, organization_id: 1 }, loading: false, logout: vi.fn() }),
}));

vi.mock("@/lib/api", () => ({
  api: {
    get: vi.fn().mockResolvedValue([]),
    post: vi.fn().mockResolvedValue({}),
    put: vi.fn().mockResolvedValue({}),
    delete: vi.fn().mockResolvedValue({}),
  },
}));

describe("settings nav", () => {
  it("switches sections", () => {
    render(<SettingsPage />);
    expect(screen.getByText("Language")).toBeInTheDocument();
    expect(screen.queryByText("Theme")).not.toBeInTheDocument();
    fireEvent.click(screen.getByText("Appearance"));
    expect(screen.getByText("Theme")).toBeInTheDocument();
    expect(screen.queryByText("Language")).not.toBeInTheDocument();
  });
});
