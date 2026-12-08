import { render, screen } from "@testing-library/react";
import MarkdownContent from "@/components/chat/MarkdownContent";

describe("MarkdownContent", () => {
  it("renders markdown and code", () => {
    render(<MarkdownContent content={"# Title\n\n```js\nconst x = 1;\n```"} />);
    expect(screen.getByText("Title")).toBeInTheDocument();
    expect(screen.getByText(/const x = 1;/)).toBeInTheDocument();
  });
});
