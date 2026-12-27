import { render, screen } from "@testing-library/react";
import ProjectCard from "@/components/projects/ProjectCard";
import { projectType } from "@/lib/projects";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));

describe("project types", () => {
  it("normalises API values and display labels", () => {
    expect(projectType({ id: 1, name: "a", type: "website" })).toBe("Website");
    expect(projectType({ id: 1, name: "a", type: "data" })).toBe("Data analysis");
    expect(projectType({ id: 1, name: "a", type: "Data analysis" })).toBe("Data analysis");
    expect(projectType({ id: 1, name: "a", type: null })).toBe("General");
  });

  it("shows the readable type and links to the project", () => {
    render(<ProjectCard project={{ id: 7, name: "Billing API", type: "coding" }} />);
    expect(screen.getByText("Coding")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Billing API" })).toHaveAttribute("href", "/projects/7");
  });
});
