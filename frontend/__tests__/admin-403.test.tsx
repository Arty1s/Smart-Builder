import { render, screen } from "@testing-library/react";
import AdminPage from "@/app/admin/page";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
}));

vi.mock("@/lib/auth", () => ({
  useAuth: () => ({ user: { id: 1, email: "a@b.com", is_admin: true, organization_id: 1 }, loading: false }),
}));

vi.mock("@/lib/api", () => ({
  api: {
    get: vi.fn().mockRejectedValue(new Error("Forbidden")),
    post: vi.fn().mockRejectedValue(new Error("Forbidden")),
    put: vi.fn().mockRejectedValue(new Error("Forbidden")),
    patch: vi.fn().mockRejectedValue(new Error("Forbidden")),
    delete: vi.fn().mockRejectedValue(new Error("Forbidden")),
  },
}));

describe("admin 403", () => {
  it("shows permission state", async () => {
    render(<AdminPage />);
    expect(await screen.findByText(/permission/i)).toBeInTheDocument();
  });
});
