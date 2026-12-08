import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import ExecutionDetailPage from "@/app/executions/[id]/page";
import { api } from "@/lib/api";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
  useParams: () => ({ id: "42" }),
}));

vi.mock("@/lib/auth", () => ({
  useAuth: () => ({ user: { id: 1, email: "a@b.com" }, loading: false }),
}));

vi.mock("@/lib/api", () => ({
  api: {
    get: vi.fn(),
    post: vi.fn(),
  },
}));

describe("ExecutionDetailPage cancel", () => {
  beforeEach(() => {
    (api.get as any).mockReset();
    (api.post as any).mockReset();
    (api.get as any).mockResolvedValue({
      id: 42,
      status: "RUNNING",
      mode: "SINGLE",
      profile: "BALANCED",
      prompt: "hi",
    });
    (global as any).fetch = vi.fn().mockResolvedValue({ body: null });
  });

  it("calls cancel API when Cancel clicked", async () => {
    render(<ExecutionDetailPage />);
    await waitFor(() => {
      expect(screen.getByText("Cancel")).toBeInTheDocument();
    });
    fireEvent.click(screen.getByText("Cancel"));
    await waitFor(() => {
      expect(api.post).toHaveBeenCalledWith("/executions/42/cancel");
    });
  });
});
