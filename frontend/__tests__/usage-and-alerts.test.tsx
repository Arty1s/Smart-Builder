import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import AlertBubble from "@/components/admin/AlertBubble";
import UsageExtras, { ReportProblem } from "@/components/usage/UsageExtras";
import { api } from "@/lib/api";
import type { MyUsage } from "@/lib/myUsage";

const auth = { user: { id: 1, is_admin: true } as { id: number; is_admin: boolean }, loading: false };
vi.mock("next/navigation", () => ({ usePathname: () => "/chat" }));
vi.mock("@/lib/auth", () => ({ useAuth: () => auth }));
vi.mock("@/lib/api", () => ({ api: { get: vi.fn(), post: vi.fn() } }));

const alert = (id: number, title: string, acknowledged_at: string | null = null) => ({ id, title, severity: "critical", acknowledged_at });

beforeEach(() => {
  vi.clearAllMocks();
  auth.user = { id: 1, is_admin: true };
});

it("tells admins about unseen alerts and never asks for them as a normal user", async () => {
  vi.mocked(api.get).mockResolvedValue({ open: [alert(1, "Seen already", "2026-01-01"), alert(2, "OpenCode has run out")], past: [], open_reports: 0 });
  const { unmount } = render(<AlertBubble />);
  expect(await screen.findByText("OpenCode has run out")).toBeInTheDocument();
  expect(screen.queryByText(/Seen already/)).toBeNull();
  unmount();
  vi.mocked(api.get).mockClear();
  auth.user = { id: 2, is_admin: false };
  render(<AlertBubble />);
  expect(api.get).not.toHaveBeenCalled();
});

it("warns near the spending limit and sends a problem report", async () => {
  vi.mocked(api.post).mockResolvedValue({ id: 1, status: "open" });
  const usage = { spend: { total_cost_usd: 9 }, simulated_records: 0, limit: { cap_usd: 10, used_pct: 0.9, state: "near" } } as MyUsage;
  render(<><UsageExtras usage={usage} /><ReportProblem /></>);
  expect(screen.getByRole("status")).toHaveTextContent("90% of your spending limit");
  fireEvent.click(screen.getByRole("button", { name: "Report a problem" }));
  expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
  fireEvent.change(screen.getByLabelText(/What went wrong/), { target: { value: "Export fails" } });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));
  await waitFor(() => expect(api.post).toHaveBeenCalledWith("/problem-reports", { message: "Export fails", page: "/chat" }));
  expect(await screen.findByText(/team has your report/)).toBeInTheDocument();
});
