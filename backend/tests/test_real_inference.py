import os
import pytest

pytestmark = pytest.mark.skipif(
    not os.getenv("OPENCODE_API_KEY"),
    reason="OPENCODE_API_KEY not set; skipping real inference test",
)


@pytest.mark.real
def test_real_inference_smoke():
    # Placeholder for real inference; not executed in mock runs.
    assert os.getenv("OPENCODE_API_KEY")
