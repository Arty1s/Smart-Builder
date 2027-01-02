import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import JoinProject from "@/components/share/JoinProject";
import SharedPage from "@/components/share/SharedPage";
import { api, ApiError } from "@/lib/api";

const assign = vi.fn();
vi.mock("@/lib/api", async (original) => ({ ...(await original<object>()), api: { get: vi.fn(), post: vi.fn() } }));

const answers = (map: Record<string, unknown>) =>
  (api.get as any).mockImplementation(async (path: string) => {
    if (map[path] === undefined) throw new ApiError("No", 404);
    return map[path];
  });
const invite = { project: "Lamp shop", invited_by: "Dana", role: "editor", state: "open", for_one_address: false };

beforeEach(() => {
  vi.clearAllMocks();
  vi.stubGlobal("location", { ...window.location, assign });
});
afterEach(() => vi.unstubAllGlobals());

describe("invite page", () => {
  it("sends someone signed out to sign in and back", async () => {
    answers({ "/invites/abc": invite });
    render(<JoinProject token="abc" />);
    expect(await screen.findByText(/Dana invited you to work on this project/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Sign in" })).toHaveAttribute("href", "/login?next=%2Fjoin%2Fabc");
  });

  it("joins and opens the project", async () => {
    answers({ "/invites/abc": invite, "/auth/me": { email: "a@b.com" } });
    (api.post as any).mockResolvedValue({ project_id: 4 });
    render(<JoinProject token="abc" />);
    fireEvent.click(await screen.findByRole("button", { name: "Join project" }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith("/projects/4"));
  });

  it("says when a link was used", async () => {
    answers({ "/invites/abc": { ...invite, state: "used" } });
    render(<JoinProject token="abc" />);
    expect(await screen.findByText(/already used this link/)).toBeInTheDocument();
  });
});

describe("shared page", () => {
  it("runs a preview in a frame that can't reach the app", async () => {
    answers({ "/public/shares/t": { kind: "preview", title: "Lamp", updated_at: "", content: "<h1>Lamp</h1>", language: "html" } });
    render(<SharedPage token="t" />);
    const frame = await screen.findByTitle("Lamp");
    expect(frame.getAttribute("sandbox")).toBe("allow-scripts allow-forms");
  });

  it("says when a link is off", async () => {
    answers({});
    render(<SharedPage token="t" />);
    expect(await screen.findByText(/switched off or never existed/)).toBeInTheDocument();
  });
});
