import { render, screen } from "@testing-library/react";
import { ThemeProvider } from "@/lib/theme";
import ChatPage from "@/app/chat/page";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
  useParams: () => ({}),
  useSearchParams: () => new URLSearchParams(),
}));

vi.mock("@/lib/auth", () => ({
  useAuth: () => ({ user: { id: 1, email: "a@b.com" }, loading: false }),
}));

vi.mock("@/lib/api", () => ({
  api: {
    get: vi.fn().mockResolvedValue([]),
    post: vi.fn().mockResolvedValue({}),
  },
}));

describe("chat page has no duplicate search", () => {
  it("does not render a second conversation list or search box", () => {
    render(
      <ThemeProvider>
        <ChatPage />
      </ThemeProvider>
    );
    expect(screen.queryByPlaceholderText("Search conversations...")).not.toBeInTheDocument();
    expect(screen.queryByText("New chat")).not.toBeInTheDocument();
  });
});
