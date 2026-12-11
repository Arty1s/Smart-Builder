import { render, screen, fireEvent } from "@testing-library/react";
import AdminPage from "@/app/admin/page";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
}));

vi.mock("@/lib/auth", () => ({
  useAuth: () => ({
    user: { id: 1, email: "a@b.com", is_admin: true, organization_id: 1 },
    loading: false,
  }),
}));

vi.mock("@/lib/api", () => ({
  api: {
    get: vi.fn().mockImplementation((path: string) => {
      if (path === "/metrics/traces?limit=200") return Promise.resolve({ traces: [], count: 0 });
      if (path === "/metrics/providers") return Promise.resolve({ providers: {} });
      if (path === "/metrics") {
        return Promise.resolve({ storage: { backend: "local", ok: true }, ratelimit_backend: "memory" });
      }
      return Promise.resolve([]);
    }),
    post: vi.fn().mockResolvedValue({}),
    put: vi.fn().mockResolvedValue({}),
    patch: vi.fn().mockResolvedValue({}),
    delete: vi.fn().mockResolvedValue({}),
  },
}));

describe("Admin observability", () => {
  it("shows honest empty states for traces and provider metrics", async () => {
    render(<AdminPage />);
    fireEvent.click(screen.getByRole("button", { name: "Observability" }));
    expect(await screen.findByText("No traces recorded")).toBeInTheDocument();
    expect(screen.getByText("No provider metrics")).toBeInTheDocument();
    expect(screen.getByText("local")).toBeInTheDocument();
    expect(screen.getByText("memory")).toBeInTheDocument();
  });
});
