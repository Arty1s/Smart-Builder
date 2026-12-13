import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import FeedbackBar from "@/components/execution/FeedbackBar";
import { api } from "@/lib/api";

vi.mock("@/lib/api", () => ({
  api: {
    get: vi.fn(),
    post: vi.fn(),
  },
}));

describe("FeedbackBar", () => {
  beforeEach(() => {
    (api.post as any).mockReset();
  });

  it("renders only when completed", () => {
    const { container } = render(
      <FeedbackBar executionId={42} status="RUNNING" />
    );
    expect(container.firstChild).toBeNull();

    const { container: c2 } = render(
      <FeedbackBar executionId={42} status="COMPLETED" />
    );
    expect(c2.firstChild).not.toBeNull();
  });

  it("submits stars, accept/reject and regenerated toggle", async () => {
    (api.post as any).mockResolvedValue({ ok: true });
    render(<FeedbackBar executionId={42} status="COMPLETED" />);

    fireEvent.click(screen.getByTestId("star-5"));
    fireEvent.click(screen.getByTestId("feedback-accept"));
    fireEvent.click(screen.getByTestId("feedback-regenerated"));
    fireEvent.click(screen.getByTestId("feedback-submit"));

    await waitFor(() => {
      expect(api.post).toHaveBeenCalledWith("/feedback", {
        execution_id: 42,
        rating: 5,
        accepted: true,
        regenerated: true,
      });
    });
    expect(screen.getByTestId("feedback-thanks")).toBeInTheDocument();
  });

  it("shows error state on failure", async () => {
    (api.post as any).mockRejectedValue(new Error("boom"));
    render(<FeedbackBar executionId={42} status="COMPLETED" />);

    fireEvent.click(screen.getByTestId("star-3"));
    fireEvent.click(screen.getByTestId("feedback-reject"));
    fireEvent.click(screen.getByTestId("feedback-submit"));

    await waitFor(() => {
      expect(screen.getByTestId("feedback-error")).toBeInTheDocument();
    });
    expect(screen.getByText("boom")).toBeInTheDocument();
  });
});