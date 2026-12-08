import pytest

from finance.simulate import simulate_margin, format_table, UNVALIDATED


@pytest.mark.mock
def test_simulator_math_sanity():
    result = simulate_margin()
    assert UNVALIDATED is True
    assert len(result["rows"]) == 4 * 3
    # cost should be non-negative
    for row in result["rows"]:
        assert row["cost_eur"] >= 0
        assert row["revenue_eur"] > 0
    # light + economy cheaper than abusive + quality
    light_eco = [r for r in result["rows"] if r["pattern"] == "light" and r["route"] == "economy"][0]
    abusive_qual = [r for r in result["rows"] if r["pattern"] == "abusive" and r["route"] == "quality"][0]
    assert light_eco["cost_eur"] < abusive_qual["cost_eur"]
    # worst case is the minimum margin
    margins = [r["margin_eur"] for r in result["rows"]]
    assert result["worst_case"]["margin_eur"] == min(margins)


@pytest.mark.mock
def test_simulator_custom_patterns():
    result = simulate_margin(
        patterns={"tiny": (1, 10, 5)},
        routing_mix={"cheap": (0.0001, 0.0002)},
        tier_prices={"BASIC": 1.0},
        pattern_tier={"tiny": "BASIC"},
    )
    assert len(result["rows"]) == 1
    row = result["rows"][0]
    expected_cost = 1 * (10 / 1000 * 0.0001 + 5 / 1000 * 0.0002)
    assert abs(row["cost_eur"] - expected_cost) < 1e-9
    assert row["revenue_eur"] == 1.0
    assert abs(row["margin_eur"] - (1.0 - expected_cost)) < 1e-9


@pytest.mark.mock
def test_simulator_format_table_contains_worst_case():
    result = simulate_margin()
    text = format_table(result)
    assert "WORST CASE" in text
    assert "UNVALIDATED" in text


@pytest.mark.mock
def test_simulator_pure_function_no_side_effects():
    a = simulate_margin()
    b = simulate_margin()
    assert a == b


@pytest.mark.mock
def test_simulator_cli_main_runs(capsys):
    from finance.simulate import main

    main()
    out = capsys.readouterr().out
    assert "WORST CASE" in out
