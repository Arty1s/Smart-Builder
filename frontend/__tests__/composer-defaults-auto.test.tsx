import { render, screen } from "@testing-library/react";
import Selectors from "@/components/chat/Selectors";

describe("composer defaults to Auto", () => {
  it("defaults routing policy to Auto and hides manual model input", () => {
    render(<Selectors />);
    const select = screen.getByRole("combobox");
    expect(select).toHaveValue("auto");
    expect(screen.queryByPlaceholderText("Manual model id")).not.toBeInTheDocument();
  });

  it("shows manual model input only when Manual", () => {
    const { rerender } = render(<Selectors routingPolicy="auto" />);
    expect(screen.queryByPlaceholderText("Manual model id")).not.toBeInTheDocument();
    rerender(<Selectors routingPolicy="manual" />);
    expect(screen.getByPlaceholderText("Manual model id")).toBeInTheDocument();
  });
});
