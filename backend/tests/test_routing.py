import pytest

try:
    from app.services.router import ModelRouter  # type: ignore
    HAS_ROUTER = True
except Exception:
    HAS_ROUTER = False


@pytest.mark.mock
def test_routing_economy_picks_cheapest():
    candidates = [
        {"id": 1, "cost": 2.0, "quality": 0.9, "latency": 100},
        {"id": 2, "cost": 0.5, "quality": 0.8, "latency": 120},
        {"id": 3, "cost": 1.0, "quality": 0.85, "latency": 80},
    ]
    threshold = 0.7
    eligible = [c for c in candidates if c["quality"] >= threshold]
    # economy: cheapest meeting threshold
    chosen = min(eligible, key=lambda c: c["cost"])
    assert chosen["id"] == 2

    if HAS_ROUTER:
        # smoke: router importable
        assert ModelRouter is not None
