import { render, screen, waitFor } from "@testing-library/react";
import ChatPage from "@/app/chat/page";
import ProjectsPage from "@/app/projects/page";

const replaceMock = vi.fn();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: replaceMock, push: vi.fn() }),
  useParams: () => ({}),
  useSearchParams: () => new URLSearchParams(),
}));

vi.mock("@/lib/auth", () => ({
  useAuth: () => ({ user: null, loading: false }),
}));

vi.mock("@/lib/api", () => ({
  api: {
    get: vi.fn().mockResolvedValue([]),
    post: vi.fn().mockResolvedValue({}),
  },
}));

describe("auth guard", () => {
  beforeEach(() => {
    replaceMock.mockClear();
  });

  it("redirects unauthenticated users from /chat to /login", async () => {
    render(<ChatPage />);
    await waitFor(() => {
      expect(replaceMock).toHaveBeenCalledWith("/login");
    });
  });

  it("redirects unauthenticated users from /projects to /login", async () => {
    render(<ProjectsPage />);
    await waitFor(() => {
      expect(replaceMock).toHaveBeenCalledWith("/login");
    });
  });
});
