import { render, screen, waitFor } from "@testing-library/react";
import ModelOnboarding from "@/components/admin/ModelOnboarding";
import { api } from "@/lib/api";

vi.mock("@/lib/api", () => ({
  api: {
    get: vi.fn(),
    post: vi.fn(),
  },
}));

describe("ModelOnboarding", () => {
  beforeEach(() => {
    (api.get as any).mockReset();
    (api.post as any).mockReset();
  });

  it("mounts and renders onboarding status", async () => {
    (api.get as any).mockResolvedValue({
      providers_configured: 1,
      providers_enabled: 1,
      models_registered: 2,
      verified_models: 1,
      benchmarked_models: 0,
      steps: [{ id: "s1", label: "Configure provider", done: true, detail: "done" }],
      next_action: "SYNC",
      discover_available: true,
    });
    render(<ModelOnboarding />);
    expect(screen.getByText("Model onboarding")).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByText(/Providers: 1/)).toBeInTheDocument();
    });
    expect(screen.getByText("Configure provider")).toBeInTheDocument();
  });
});