import { render, screen } from "@testing-library/react";
import MonthlyReportView from "@/components/efficiency/MonthlyReport";

describe("MonthlyReport empty state", () => {
  it("shows empty state when no data", () => {
    render(<MonthlyReportView data={null} loading={false} error={null} month="2025-01" />);
    expect(screen.getByText(/No data for 2025-01\./)).toBeInTheDocument();
  });

  it("shows empty state with default message when no month", () => {
    render(<MonthlyReportView data={null} loading={false} error={null} />);
    expect(screen.getByText(/No monthly report data available\./)).toBeInTheDocument();
  });
});
