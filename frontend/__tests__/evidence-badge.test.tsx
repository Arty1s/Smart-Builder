import { render, screen } from "@testing-library/react";
import EvidenceBadge from "@/components/efficiency/EvidenceBadge";

describe("EvidenceBadge", () => {
  it("renders all evidence levels including UNKNOWN", () => {
    const levels = ["MEASURED", "VERIFIED_OFFICIAL", "CALCULATED_ESTIMATE", "OBSERVED", "UNKNOWN"];
    for (const lvl of levels) {
      const { unmount } = render(<EvidenceBadge evidence={lvl} />);
      expect(screen.getByText(lvl)).toBeInTheDocument();
      unmount();
    }
  });
});
