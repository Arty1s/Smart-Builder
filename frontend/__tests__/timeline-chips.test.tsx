import { render, screen } from "@testing-library/react";
import TaskChips from "@/components/execution/TaskChips";

describe("timeline task chips", () => {
  it("shows chips when assigned_model_name and metadata.stage present", () => {
    render(
      <TaskChips
        task={{
          title: "Build API",
          assigned_model_name: "GPT-4o",
          metadata: { stage: "implementation" },
          role: "developer",
        }}
      />
    );
    expect(screen.getByText("GPT-4o")).toBeInTheDocument();
    expect(screen.getByText("implementation")).toBeInTheDocument();
    expect(screen.getByText("developer")).toBeInTheDocument();
  });

  it("renders no chips and does not crash when fields absent", () => {
    const { container } = render(<TaskChips task={{ title: "Plain task" }} />);
    expect(container.querySelectorAll("span.rounded-full")).toHaveLength(0);
  });
});
