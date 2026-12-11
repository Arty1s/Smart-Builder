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

const SECRET = "sk_live_ONCEONLYSECRETVALUE1234";

vi.mock("@/lib/api", () => ({
  api: {
    get: vi.fn().mockImplementation((path: string) => {
      if (path === "/keys") {
        return Promise.resolve([
          {
            id: 9,
            name: "ci",
            key_prefix: "sk_live_abcd…",
            scopes: ["read"],
            is_active: true,
            last_used_at: null,
          },
        ]);
      }
      return Promise.resolve([]);
    }),
    post: vi.fn().mockImplementation((path: string) => {
      if (path === "/keys") {
        return Promise.resolve({
          id: 10,
          name: "new-key",
          key_prefix: "sk_live_wxyz…",
          scopes: ["read"],
          is_active: true,
          secret: SECRET,
        });
      }
      return Promise.resolve({});
    }),
    put: vi.fn().mockResolvedValue({}),
    delete: vi.fn().mockResolvedValue({}),
  },
}));

describe("API key secret handling", () => {
  it("shows the secret once in a dialog, then only the prefix in the list", async () => {
    render(<SettingsPage />);
    fireEvent.click(screen.getByRole("button", { name: "API keys" }));
    expect(await screen.findByText("ci")).toBeInTheDocument();
    expect(screen.getByText("sk_live_abcd…")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Key name"), { target: { value: "new-key" } });
    fireEvent.click(screen.getByRole("button", { name: "Create key" }));
    expect(await screen.findByText(SECRET)).toBeInTheDocument();
    expect(screen.getAllByText(/shown once/i).length).toBeGreaterThan(0);

    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(screen.queryByText(SECRET)).not.toBeInTheDocument();
    // List reload never contains the full secret.
    expect(screen.getByText("sk_live_abcd…")).toBeInTheDocument();
    expect(screen.queryByText(/sk_live_ONCEONLY/)).not.toBeInTheDocument();
  });
});
