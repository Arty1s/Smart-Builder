import { render, screen } from "@testing-library/react";
import ModeSelector from "@/components/chat/ModeSelector";

describe("execution mode descriptions", () => {
  it("renders all four exact descriptions", () => {
    render(<ModeSelector value="AUTO" onChange={() => {}} />);
    expect(screen.getByText("One model, direct execution.")).toBeInTheDocument();
    expect(screen.getByText("One AI model. Multiple specialized agents working together.")).toBeInTheDocument();
    expect(screen.getByText("Different AI models selected for their strengths across your tasks.")).toBeInTheDocument();
    expect(screen.getByText("Skept chooses the most appropriate execution strategy for your request.")).toBeInTheDocument();
  });
});
