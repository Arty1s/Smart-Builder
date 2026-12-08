import { render, screen, fireEvent } from "@testing-library/react";
import Selectors from "@/components/chat/Selectors";

describe("Selectors", () => {
  it("shows manual model input only when policy is MANUAL", () => {
    const onManualModel = vi.fn();
    const { rerender } = render(
      <Selectors mode="SINGLE" profile="BALANCED" routingPolicy="AUTOMATIC" onMode={() => {}} onProfile={() => {}} onRoutingPolicy={() => {}} onManualModel={onManualModel} />
    );
    expect(screen.queryByPlaceholderText("Manual model id")).not.toBeInTheDocument();

    rerender(
      <Selectors mode="SINGLE" profile="BALANCED" routingPolicy="MANUAL" onMode={() => {}} onProfile={() => {}} onRoutingPolicy={() => {}} onManualModel={onManualModel} />
    );
    const input = screen.getByPlaceholderText("Manual model id");
    fireEvent.change(input, { target: { value: "gpt-4" } });
    expect(onManualModel).toHaveBeenCalledWith("gpt-4");
  });
});
