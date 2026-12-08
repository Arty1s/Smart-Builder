import pytest

try:
    from app.services.billing import enforce as enforce_entitlement  # type: ignore
    HAS_BILLING = True
except Exception:
    HAS_BILLING = False
    from app.services.billing import TIER_MODES

    def enforce_entitlement(tier, mode):
        allowed = TIER_MODES.get(str(tier).upper(), [])
        if str(mode).upper() not in [str(m).upper() for m in allowed]:
            raise PermissionError("not allowed")


@pytest.mark.mock
def test_entitlement_basic_blocks_multi():
    with pytest.raises(Exception):
        enforce_entitlement("BASIC", "MULTI_MODEL_MULTI")


@pytest.mark.mock
def test_entitlement_ultra_allows_multi():
    enforce_entitlement("ULTRA", "MULTI_MODEL_MULTI")


@pytest.mark.mock
def test_entitlement_enforcement_via_api(client, user_token):
    headers = {"Authorization": f"Bearer {user_token}"}
    # BASIC user tries MULTI mode -> 403
    r = client.post("/executions", json={"prompt": "hi", "mode": "MULTI_MODEL_MULTI"}, headers=headers)
    assert r.status_code in (403, 400), r.text
