import { render, screen, waitFor } from "@testing-library/react";
import MonthlyReportPage from "@/app/reports/monthly/page";
import { getMonthlyReport } from "@/lib/costApi";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
  useParams: () => ({}),
}));

vi.mock("@/lib/auth", () => ({
  useAuth: () => ({ user: { id: 1, email: "a@b.com" }, loading: false }),
}));

vi.mock("@/lib/api", () => {
  class ApiError extends Error {
    status: number;
    constructor(message: string, status: number) {
      super(message);
      this.status = status;
    }
  }
  return {
    api: { get: vi.fn(), post: vi.fn() },
    ApiError,
  };
});

vi.mock("@/lib/costApi", () => ({
  getMonthlyReport: vi.fn(),
}));

describe("monthly 404 empty state", () => {
  beforeEach(() => {
    (getMonthlyReport as any).mockReset();
  });

  it("renders empty state instead of error banner on 404", async () => {
    const { ApiError } = await import("@/lib/api");
    (getMonthlyReport as any).mockRejectedValue(new (ApiError as any)("not found", 404));
    render(<MonthlyReportPage />);
    await waitFor(() => {
      expect(screen.getByText(/No data for/)).toBeInTheDocument();
    });
    expect(screen.queryByText(/not found/)).not.toBeInTheDocument();
  });
});
