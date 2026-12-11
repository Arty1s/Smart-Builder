import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import MemoryTab from "@/components/projects/MemoryTab";
import { api } from "@/lib/api";

vi.mock("@/lib/api", () => ({
  api: {
    post: vi.fn(),
    delete: vi.fn(),
  },
}));

describe("project Memory tab", () => {
  beforeEach(() => {
    (api.post as any).mockReset();
    (api.delete as any).mockReset();
  });

  it("renders indexed documents and search results with score badges", async () => {
    (api.post as any).mockResolvedValue([
      {
        chunk_id: 11,
        document_id: 4,
        name: "notes.md",
        text: "Skept challenges blind loyalty towards AIs.",
        score: 0.87,
      },
    ]);
    render(
      <MemoryTab
        projectId={3}
        documents={[
          {
            id: 4,
            name: "notes.md",
            content_type: "text/markdown",
            status: "ready",
            token_count: 42,
          },
        ]}
        onChanged={vi.fn()}
      />
    );
    expect(screen.getByText("notes.md")).toBeInTheDocument();
    expect(screen.getByText(/42 tokens/)).toBeInTheDocument();
    expect(screen.getByText(/not provided by API/)).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Search memory"), { target: { value: "loyalty" } });
    fireEvent.click(screen.getByRole("button", { name: "Search" }));
    expect(await screen.findByText(/score 0\.87/)).toBeInTheDocument();
    expect(screen.getByText(/challenges blind loyalty/)).toBeInTheDocument();
    expect(api.post).toHaveBeenCalledWith("/projects/3/search", { query: "loyalty", k: 8 });
  });

  it("rejects a document larger than 200KB before calling the API", async () => {
    render(<MemoryTab projectId={3} documents={[]} onChanged={vi.fn()} />);
    fireEvent.change(screen.getByLabelText("Document name"), { target: { value: "big.txt" } });
    fireEvent.change(screen.getByLabelText("Document text"), {
      target: { value: "x".repeat(200 * 1024 + 1) },
    });
    fireEvent.click(screen.getByRole("button", { name: /Add to memory/i }));
    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(/too large/i);
    });
    expect(api.post).not.toHaveBeenCalled();
  });
});
