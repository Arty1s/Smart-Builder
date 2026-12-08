import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import EfficiencyReport from "@/components/efficiency/EfficiencyReport";
import * as costApi from "@/lib/costApi";

const getEfficiencyMock = costApi.getEfficiency as unknown as ReturnType<typeof vi.fn>;

vi.mock("@/lib/costApi", () => ({
  getEfficiency: vi.fn(),
  getEfficiencyDetailed: vi.fn(),
}));

describe("EfficiencyReport", () => {
  beforeEach(() => {
    getEfficiencyMock.mockReset();
  });

  it("renders evidence badges", async () => {
    getEfficiencyMock.mockResolvedValue({
      execution_id: 1,
      actual_cost_usd: 0.12,
      duration_s: 3,
      models_used: ["m1"],
      agents_used: ["a1"],
      counterfactuals: [
        {
          competitor: "claude",
          cost_central_usd: 0.2,
          cost_low_usd: 0.15,
          cost_high_usd: 0.25,
          evidence: "VERIFIED_OFFICIAL",
        },
      ],
      validation_summary: { ok: true },
    });

    render(<EfficiencyReport executionId={1} />);
    fireEvent.click(screen.getByRole("button"));

    await waitFor(() => {
      expect(screen.getByText("VERIFIED_OFFICIAL")).toBeInTheDocument();
    });
    expect(screen.getAllByText("MEASURED").length).toBeGreaterThan(0);
  });

  it("renders UNKNOWN evidence", async () => {
    getEfficiencyMock.mockResolvedValue({
      execution_id: 2,
      actual_cost_usd: 0.12,
      duration_s: 3,
      models_used: ["m1"],
      agents_used: ["a1"],
      counterfactuals: [
        {
          competitor: "gemini",
          cost_central_usd: null,
          cost_low_usd: null,
          cost_high_usd: null,
          evidence: "UNKNOWN",
        },
      ],
      validation_summary: null,
    });

    render(<EfficiencyReport executionId={2} />);
    fireEvent.click(screen.getByRole("button"));

    await waitFor(() => {
      expect(screen.getAllByText("UNKNOWN").length).toBeGreaterThan(0);
    });
  });
});
