import { fireEvent, render, screen } from "@testing-library/react";
import RoutingTransparency from "@/components/execution/RoutingTransparency";

describe("RoutingTransparency verification evidence", () => {
  it("renders per-check evidence with pass/fail and a partial badge", () => {
    render(
      <RoutingTransparency
        execution={{ id: 7, status: "COMPLETED", mode: "SINGLE", profile: "BALANCED" } as any}
        events={[
          {
            id: 1,
            execution_id: 7,
            event_type: "VALIDATION",
            payload: {
              verification: {
                status: "PARTIALLY_VERIFIED",
                evidence: [
                  {
                    check: "software_tests_pass",
                    source: "deterministic",
                    passed: false,
                    reasons: ["2 tests failed"],
                  },
                ],
              },
            },
            sequence: 1,
          } as any,
        ]}
      />
    );
    expect(screen.getByText("PARTIALLY")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /routing transparency/i }));
    expect(screen.getByText("Verification evidence")).toBeInTheDocument();
    expect(screen.getByText(/software_tests_pass/)).toBeInTheDocument();
    expect(screen.getByText("Fail")).toBeInTheDocument();
    expect(screen.getByText(/2 tests failed/)).toBeInTheDocument();
  });

  it("does not claim verification when no evidence was emitted", () => {
    render(
      <RoutingTransparency
        execution={{ id: 8, status: "COMPLETED", mode: "SINGLE", profile: "BALANCED" } as any}
        events={[]}
      />
    );
    expect(screen.getByText("UNVERIFIED")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /routing transparency/i }));
    expect(screen.getByText(/No per-check evidence/)).toBeInTheDocument();
  });
});
