import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import ProjectFiles from "@/components/projects/ProjectFiles";
import { api } from "@/lib/api";

vi.mock("@/lib/api", () => ({
  api: {
    get: vi.fn(),
    post: vi.fn(),
    patch: vi.fn(),
    delete: vi.fn(),
  },
  downloadProjectFile: vi.fn(),
}));

describe("ProjectFiles", () => {
  beforeEach(() => {
    (api.get as any).mockReset();
    (api.post as any).mockReset();
    (api.patch as any).mockReset();
    (api.delete as any).mockReset();
    (api.get as any).mockResolvedValue([
      { id: 1, name: "readme.md", folder: "docs", size: 120, created_at: "2026-01-01T00:00:00Z" },
    ]);
    (api.post as any).mockResolvedValue({ id: 2, name: "uploaded.txt" });
  });

  it("renders file list and uploads via API", async () => {
    render(<ProjectFiles projectId={5} />);
    await waitFor(() => {
      expect(screen.getByText("readme.md")).toBeInTheDocument();
    });
    expect(screen.getByText("docs")).toBeInTheDocument();

    const input = screen.getByLabelText("Choose file") as HTMLInputElement;
    const file = new File(["hello"], "uploaded.txt", { type: "text/plain" });
    fireEvent.change(input, { target: { files: [file] } });

    fireEvent.click(screen.getByRole("button", { name: /Upload/i }));
    await waitFor(() => {
      expect(api.post).toHaveBeenCalled();
    });
    const [path, body] = (api.post as any).mock.calls[0];
    expect(path).toBe("/projects/5/files");
    expect(body instanceof FormData).toBe(true);
  });
});