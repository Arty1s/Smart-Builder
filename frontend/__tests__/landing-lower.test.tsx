import { fireEvent, render, screen } from "@testing-library/react";
import LoyaltyCard from "@/components/site/landing/LoyaltyCard";
import SavingsCalc from "@/components/site/landing/SavingsCalc";
import Receipt from "@/components/site/landing/Receipt";
import WhoSees from "@/components/site/landing/WhoSees";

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
    fireEvent.click(screen.getByRole("button", { name: "Claude Pro" }));
    fireEvent.click(screen.getByRole("button", { name: "ChatGPT Plus" }));
    expect(screen.getByText(/Same money/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Google AI Pro" }));
    expect(screen.getByText(/Start from/)).toBeInTheDocument();
  });

  it("receipts add up and are marked as examples", () => {
    render(<Receipt />);
    expect(screen.getByText("Example receipt")).toBeInTheDocument();
    expect(screen.getByText("$0.68")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "A market report" }));
    expect(screen.getByText("$0.71")).toBeInTheDocument();
    expect(screen.getByText("-57%")).toBeInTheDocument();
  });

  it("redacts the prompt for everyone but its owner", () => {
    render(<WhoSees />);
    expect(screen.getAllByText("Redacted")).toHaveLength(3);
    fireEvent.click(screen.getByRole("button", { name: "You" }));
    expect(screen.getAllByText("Redacted")).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "Another customer" }));
    expect(screen.getAllByText("Redacted")).toHaveLength(4);
  });
});
