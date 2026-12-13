import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import ApprovalBanner from "@/components/execution/ApprovalBanner";
import { api } from "@/lib/api";

vi.mock("@/lib/api", () => ({
  api: {
    get: vi.fn(),
    post: vi.fn(),
  },
}));

describe("ApprovalBanner", () => {
  beforeEach(() => {
    (api.post as any).mockReset();
  });

  it("shows only when awaiting approval and calls approve endpoint", async () => {
    (api.post as any).mockResolvedValue({ ok: true });
    const events = [
      {
        id: 1,
        execution_id: 42,
        event_type: "plan_revision",
        payload: {
          pending: true,
          summary: "Switch to cheaper model",
          cost_delta: 0.12,
          changes: ["Use model B", "Reduce tokens"],
        },
        sequence: 1,
        created_at: null,
      },
    ] as any;

    const { container } = render(
      <ApprovalBanner executionId={42} status="AWAITING_APPROVAL" events={events} />
    );
    expect(screen.getByText("Approval required")).toBeInTheDocument();
    expect(screen.getByText("Switch to cheaper model")).toBeInTheDocument();
    expect(screen.getByText("Use model B")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    await waitFor(() => {
      expect(api.post).toHaveBeenCalledWith("/executions/42/approve", { approved: true });
    });
  });

  it("does not render when not awaiting", () => {
    const { container } = render(
      <ApprovalBanner executionId={42} status="RUNNING" events={[]} />
    );
    expect(container.firstChild).toBeNull();
  });
});