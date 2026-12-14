import { render, screen, fireEvent, waitFor, within } from "@testing-library/react";
import ProjectFiles from "@/components/projects/ProjectFiles";
import { api, ApiError, fetchProjectFileBlob } from "@/lib/api";

vi.mock("@/lib/api", () => ({
  api: {
    get: vi.fn(),
    post: vi.fn(),
    patch: vi.fn(),
    delete: vi.fn(),
    put: vi.fn(),
  },
  downloadProjectFile: vi.fn(),
  fetchProjectFileBlob: vi.fn(),
  ApiError: class ApiError extends Error {
    status: number;
    body?: string;
    constructor(message: string, status: number, _retry?: number, body?: string) {
      super(message);
      this.status = status;
      this.body = body;
    }
  },
}));

describe("ProjectFiles versions & replace", () => {
  beforeEach(() => {
    (api.get as any).mockReset();
    (api.post as any).mockReset();
    (api.patch as any).mockReset();
    (api.delete as any).mockReset();
    (api.put as any).mockReset();
    (api.get as any).mockImplementation((path: string) => {
      if (path.includes("/versions")) {
        return Promise.resolve([
          {
            version: 2,
            size: 50,
            sha256: "abc",
            created_at: "2026-01-02T00:00:00Z",
            execution_id: 9,
            note: "auto",
          },
        ]);
      }
      return Promise.resolve([
        { id: 1, name: "readme.md", folder: "docs", size: 120, created_at: "2026-01-01T00:00:00Z", version: 3 },
      ]);
    });
    (api.post as any).mockResolvedValue({ id: 1, name: "readme.md" });
    (api.put as any).mockResolvedValue({ id: 1, name: "readme.md" });
  });

  it("shows versions list and calls rollback", async () => {
    render(<ProjectFiles projectId={5} />);
    await waitFor(() => expect(screen.getByText("readme.md")).toBeInTheDocument());

    fireEvent.click(screen.getByRole("button", { name: /History/i }));
    await waitFor(() => expect(screen.getByText("v2")).toBeInTheDocument());
    expect(screen.getByText("50 B")).toBeInTheDocument();
    expect(screen.getByText(/execution: 9/)).toBeInTheDocument();
    expect(screen.getByText(/note: auto/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Rollback/i }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: /Rollback/i }));

    await waitFor(() => {
      expect(api.post).toHaveBeenCalledWith("/projects/5/files/1/rollback", { version: 2 });
    });
  });

  it("surfaces 409 conflict message on replace", async () => {
    (api.put as any).mockImplementation(() => {
      const err: any = new Error("Conflict");
      err.status = 409;
      err.body = JSON.stringify({ detail: { current_version: 7 } });
      throw err;
    });

    render(<ProjectFiles projectId={5} />);
    await waitFor(() => expect(screen.getByText("readme.md")).toBeInTheDocument());

    const input = screen.getByLabelText(/Replace readme.md/i) as HTMLInputElement;
    const f = new File(["x"], "new.md", { type: "text/plain" });
    fireEvent.change(input, { target: { files: [f] } });

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(
        "This file changed since you opened it (current version 7). Refresh and try again."
      );
    });
    const putCall = (api.put as any).mock.calls[0];
    expect(putCall[0]).toBe("/projects/5/files/1/content");
    expect(putCall[1] instanceof FormData).toBe(true);
    expect((putCall[1] as FormData).get("expected_version")).toBe("3");
  });
});

describe("ProjectFiles thumbnails", () => {
  beforeEach(() => {
    (api.get as any).mockReset();
    (api.get as any).mockResolvedValue([
      { id: 1, name: "pic.png", folder: null, size: 10, content_type: "image/png", created_at: "2026-01-01T00:00:00Z" },
      { id: 2, name: "notes.txt", folder: null, size: 10, content_type: "text/plain", created_at: "2026-01-01T00:00:00Z" },
    ]);
    (fetchProjectFileBlob as any).mockReset();
    (fetchProjectFileBlob as any).mockResolvedValue("blob:thumb");
  });

  it("renders thumbnail for png but not txt", async () => {
    render(<ProjectFiles projectId={5} />);
    await waitFor(() => expect(screen.getByText("pic.png")).toBeInTheDocument());
    await waitFor(() => expect(screen.getAllByRole("img")).toHaveLength(1));
    expect(screen.getByRole("img")).toHaveAttribute("alt", "pic.png");
    expect(screen.getByRole("img")).toHaveAttribute("src", "blob:thumb");
    // fetch called for png only
    await waitFor(() => expect(fetchProjectFileBlob).toHaveBeenCalledWith(5, 1));
  });
});