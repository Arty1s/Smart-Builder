import { fireEvent, render, screen } from "@testing-library/react";
import RoutingTransparency from "@/components/execution/RoutingTransparency";

describe("RoutingTransparency", () => {
  it("renders models, escalation, verification", () => {
    render(
      <RoutingTransparency
        execution={{ id: 1, status: "COMPLETED", mode: "SINGLE", profile: "BALANCED", total_cost: 0.5 } as any}
        events={[
          {
            id: 1,
            execution_id: 1,
            event_type: "ROUTE_DECISION",
            payload: { model_id: "mock-echo", rationale: "best", candidates: [{ model_id: "mock-echo" }] },
            sequence: 1,
          } as any,
        ]}
      />
    );
    fireEvent.click(screen.getByRole("button", { name: /routing transparency/i }));
    expect(screen.getByText(/Models used:/)).toBeInTheDocument();
    expect(screen.getByText(/mock-echo/)).toBeInTheDocument();
    expect(screen.getByText(/Escalation occurred:/)).toBeInTheDocument();
    expect(screen.getByText(/Verification status:/)).toBeInTheDocument();
  });
});