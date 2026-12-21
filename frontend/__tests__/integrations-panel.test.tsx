import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import IntegrationsPanel from "@/components/settings/IntegrationsPanel";

const catalog = {
  integrations: [
    {
      kind: "telegram",
      label: "Telegram bot",
      category: "Messaging",
      description: "Chat from Telegram.",
      available: true,
      fields: [
        { name: "bot_token", label: "Bot token", type: "password", required: true, secret: true },
      ],
    },
    { kind: "github", label: "GitHub", category: "Developer", description: "Repos.", available: false, fields: [] },
  ],
};

const connection = {
  id: 7,
  kind: "telegram",
  name: "My bot",
  status: "active",
  config: { bot_username: "skept_bot", bot_link: "https://t.me/skept_bot", link_code: "ab12cd34", allowed_chats: [] },
  secrets_set: ["bot_token"],
};

const post = vi.fn();

vi.mock("@/lib/api", () => ({
  api: {
    get: vi.fn((path: string) =>
      Promise.resolve(path === "/integrations/catalog" ? catalog : [])
    ),
    post: (...args: unknown[]) => post(...args),
    patch: vi.fn(),
    delete: vi.fn(),
  },
}));

describe("IntegrationsPanel", () => {
  it("lists connectors, planned ones, and connects a Telegram bot", async () => {
    post.mockResolvedValue(connection);
    render(<IntegrationsPanel />);
    expect(await screen.findByText("Nothing connected yet")).toBeInTheDocument();
    expect(screen.getByText("GitHub")).toBeInTheDocument();
    expect(screen.getByText("Coming soon", { selector: "h2" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Connect" }));
    fireEvent.change(screen.getByLabelText(/Bot token/), { target: { value: "123:abc" } });
    const buttons = screen.getAllByRole("button", { name: "Connect" });
    fireEvent.click(buttons[buttons.length - 1]);

    await waitFor(() =>
      expect(post).toHaveBeenCalledWith("/integrations", {
        kind: "telegram",
        name: undefined,
        data: { bot_token: "123:abc" },
      })
    );
    expect(await screen.findByText("My bot")).toBeInTheDocument();
    expect(screen.getByText("/link ab12cd34")).toBeInTheDocument();
    expect(screen.getByText("@skept_bot")).toBeInTheDocument();
  });
});
