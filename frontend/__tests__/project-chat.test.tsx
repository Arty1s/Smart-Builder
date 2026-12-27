import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import ProjectChat from "@/components/projects/ProjectChat";
import { api } from "@/lib/api";
import { FAILED_NOTE } from "@/lib/chatRun";
import { streamSSE } from "@/lib/sse";

vi.mock("@/lib/api", () => ({ api: { get: vi.fn(), post: vi.fn() } }));
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ user: null, loading: false }) }));
vi.mock("@/lib/sse", () => ({ streamSSE: vi.fn() }));

const event = (name: string, payload: unknown = {}, sequence = 1) => ({ event: name, data: { payload, sequence } });
const stream = (...events: unknown[]) =>
  (streamSSE as any).mockImplementation(async function* () {
    yield* events;
  });
const saved = (...rows: [string, string, number?][]) =>
  (api.get as any).mockResolvedValue(rows.map(([role, content, execution_id], i) => ({ id: i + 1, role, content, execution_id })));

beforeEach(() => {
  vi.clearAllMocks();
  window.HTMLElement.prototype.scrollIntoView = vi.fn();
});

describe("ProjectChat", () => {
  it("reopens a chat with its saved messages", async () => {
    saved(["user", "Describe the lamp", 7], ["assistant", "A warm walnut lamp.", 7]);
    render(<ProjectChat projectId={3} conversationId={5} />);
    expect(await screen.findByText("A warm walnut lamp.")).toBeInTheDocument();
    expect(streamSSE).not.toHaveBeenCalled();
  });

  it("picks up a run that was still going", async () => {
    saved(["user", "Describe the lamp", 7]);
    stream(event("agent:task_completed", { output: "Finished while you were away." }));
    render(<ProjectChat projectId={3} conversationId={5} />);
    expect(await screen.findByText("Finished while you were away.")).toBeInTheDocument();
    expect((streamSSE as any).mock.calls[0][0]).toBe("/executions/7/events");
  });

  it("sends the project with the task, and shows the answer without progress lines", async () => {
    (api.post as any).mockImplementation(async (path: string) => (path === "/conversations" ? { id: 9 } : { id: 11 }));
    stream(event("ANALYZING"), event("agent:task_completed", { output: "Forty-nine euros." }, 2), event("done"));
    const created = vi.fn();
    render(<ProjectChat projectId={3} conversationId={null} onConversationCreated={created} />);
    const box = screen.getByPlaceholderText("Ask anything about this project...");
    fireEvent.change(box, { target: { value: "How much is the lamp?" } });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(await screen.findByText("Forty-nine euros.")).toBeInTheDocument();
    expect(created).toHaveBeenCalledWith(9);
    expect(api.post).toHaveBeenCalledWith("/executions", expect.objectContaining({ project_id: 3, conversation_id: 9 }));
    await waitFor(() => expect(screen.queryByText(/Understanding|Working/)).not.toBeInTheDocument());
  });

  it("says once that a run failed", async () => {
    saved(["user", "Describe the lamp", 7]);
    stream(event("agent:task_error", { error: "boom" }), event("FAILED", {}, 2), event("FAILED", {}, 3));
    render(<ProjectChat projectId={3} conversationId={5} />);
    expect(await screen.findAllByText(FAILED_NOTE)).toHaveLength(1);
  });
});
