import { act, fireEvent, render, screen } from "@testing-library/react";
import LoyaltyCard from "@/components/site/landing/LoyaltyCard";
import SavingsCalc from "@/components/site/landing/SavingsCalc";
import Receipt from "@/components/site/landing/Receipt";
import EngineDemo from "@/components/site/landing/EngineDemo";

describe("landing: lower sections", () => {
  it("loyalty card names the better fit and can be filled and reset", () => {
    render(<LoyaltyCard />);
    fireEvent.click(screen.getByRole("button", { name: "Stamp for a product name" }));
    expect(screen.getByText(/The job wanted a creative writer/)).toBeInTheDocument();
    screen.getAllByRole("button", { pressed: false }).forEach((b) => fireEvent.click(b));
    fireEvent.click(screen.getByRole("button", { name: /Tear it up/ }));
    expect(screen.queryAllByRole("button", { pressed: true })).toHaveLength(0);
  });

  it("savings follow the selected subscriptions and edited prices", () => {
    render(<SavingsCalc />);
    expect(screen.getByText("€240.00")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("ChatGPT Plus monthly price"), { target: { value: "30" } });
    expect(screen.getByText("€360.00")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("checkbox", { name: "Claude Pro" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "ChatGPT Plus" }));
    expect(screen.getByText(/Same money/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("checkbox", { name: "Google AI Pro" }));
    expect(screen.getByText(/a month to start/)).toBeInTheDocument();
  });

  it("receipts add up and are marked as examples", () => {
    render(<Receipt />);
    expect(screen.getByText("Example receipt")).toBeInTheDocument();
    expect(screen.getByText("$0.68")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "A market report" }));
    expect(screen.getByText("$0.71")).toBeInTheDocument();
    expect(screen.getByText("-57%")).toBeInTheDocument();
  });

  it("engine re-wires for the task and compares with the chosen favourite", () => {
    render(<EngineDemo />);
    expect(screen.getByRole("button", { name: /^Model B, Developer/ })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Write" }));
    expect(screen.getByRole("button", { name: /^Model E, .*Writer/ })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^Model A,/ }));
    expect(screen.getByRole("columnheader", { name: "Model A" })).toBeInTheDocument();
  });

  it("running the engine walks through to delivered, and a new setting resets it", () => {
    vi.useFakeTimers();
    render(<EngineDemo />);
    fireEvent.click(screen.getByRole("button", { name: "Run the engine" }));
    expect(screen.getByText("Analyzing")).toBeInTheDocument();
    act(() => vi.advanceTimersByTime(3000));
    expect(screen.getByText("Delivered")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Research" }));
    expect(screen.getByText("Ready")).toBeInTheDocument();
    vi.useRealTimers();
  });
});
