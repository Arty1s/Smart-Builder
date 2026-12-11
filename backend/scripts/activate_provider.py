#!/usr/bin/env python
"""Activate an OpenCode provider: discover, register, test.

Usage:
    cd backend && python scripts/activate_provider.py --discover
    cd backend && python scripts/activate_provider.py --register --models a,b
    cd backend && python scripts/activate_provider.py --test MODEL
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import httpx

OWNER_INSTRUCTIONS = (
    "Provider key not configured.\n"
    "Owner action: `opencode auth login` (or `export OPENCODE_API_KEY=...`) "
    "then `cd backend && python scripts/activate_provider.py --discover`."
)

MAX_USD = float(os.getenv("ACTIVATE_MAX_USD", "0.05"))


def _key() -> str | None:
    return os.getenv("OPENCODE_API_KEY") or os.getenv("OPENCODE_KEY")


def _base() -> str:
    return (os.getenv("OPENCODE_BASE_URL") or "https://api.opencode.example").rstrip("/")


def _refuse_no_key() -> None:
    print(OWNER_INSTRUCTIONS, file=sys.stderr)
    raise SystemExit(2)


def _headers() -> dict:
    return {"Authorization": f"Bearer {_key()}"}


def discover() -> int:
    key = _key()
    if not key:
        _refuse_no_key()
    base = _base()
    url = base + "/models"
    try:
        resp = httpx.get(url, headers=_headers(), timeout=30.0)
        resp.raise_for_status()
        data = resp.json()
    except Exception as exc:
        print(f"discovery failed: {type(exc).__name__}", file=sys.stderr)
        return 1
    ids: list[str] = []
    items = data
    if isinstance(data, dict):
        if isinstance(data.get("data"), list):
            items = data["data"]
        elif isinstance(data.get("models"), list):
            items = data["models"]
        else:
            items = list(data.values())
    if not isinstance(items, list):
        items = [items]
    for item in items:
        if isinstance(item, dict):
            mid = item.get("id") or item.get("name") or item.get("model")
        else:
            mid = str(item)
        if mid is not None:
            ids.append(str(mid))
    print(f"discovered {len(ids)} models")
    if ids:
        print("sample: " + ", ".join(ids[:5]))
    return 0


def register(models_arg: str | None) -> int:
    key = _key()
    if not key:
        _refuse_no_key()
    model_ids = [m.strip() for m in (models_arg or "").split(",") if m.strip()]
    if not model_ids:
        print("--models a,b is required with --register", file=sys.stderr)
        return 1

    from app.db import SessionLocal, init_db
    from app.models import Model, Provider, ProviderCredential
    from app.core.security import encrypt_credentials

    init_db()
    db = SessionLocal()
    try:
        provider = Provider(
            name="opencode",
            kind="openai-compatible",
            base_url=_base(),
            is_enabled=True,
            is_healthy=True,
            is_mock=False,
        )
        db.add(provider)
        db.flush()
        cred = ProviderCredential(
            provider_id=provider.id,
            organization_id=provider.organization_id,
            encrypted_blob=encrypt_credentials({"api_key": key}),
            key_version="v1",
        )
        db.add(cred)
        created = 0
        for mid in model_ids:
            existing = db.query(Model).filter(Model.provider_id == provider.id, Model.name == mid).first()
            if existing is not None:
                continue
            db.add(
                Model(
                    provider_id=provider.id,
                    organization_id=provider.organization_id,
                    name=mid,
                    display_name=mid,
                    is_enabled=False,
                    is_verified=False,
                )
            )
            created += 1
        db.commit()
        print(f"registered provider {provider.id} with {created} new models (verified=false)")
        return 0
    finally:
        db.close()


def test_model(model: str) -> int:
    key = _key()
    if not key:
        _refuse_no_key()
    if MAX_USD < 0:
        print("budget guard failed", file=sys.stderr)
        return 1

    from app.services.providers.base import ChatRequest
    from app.services.providers.gateway import ProviderGateway
    from app.services.providers.opencode import read_env_config

    async def _run() -> int:
        gw = ProviderGateway.from_env(require_key=False) if False else None
        # Build gateway manually to use discovered base/key
        from app.services.providers.gateway import ProviderConfig, ProviderGateway

        cfg = ProviderConfig(
            provider_id="opencode",
            type="opencode",
            base_url=_base(),
            api_key=key,
            options={
                "timeout": 30.0,
                "models_path": "/models",
                "max_tokens_cap": 16,
                "max_budget_usd": MAX_USD,
                "cli_orchestration": False,
                "inference_api": True,
            },
        )
        gateway = ProviderGateway(configs={"opencode": cfg})
        req = ChatRequest(
            model=model,
            messages=[{"role": "user", "content": "hi"}],
            max_tokens=16,
        )
        try:
            resp = await gateway.chat("opencode", req)
        except Exception as exc:
            print(f"test failed: {type(exc).__name__}: {exc}", file=sys.stderr)
            return 1
        print(
            f"model={model} input_tokens={resp.input_tokens} "
            f"output_tokens={resp.output_tokens} cost_usd={getattr(resp, 'cost_usd', None)} "
            f"mock={getattr(resp, 'is_mock', False)}"
        )
        return 0

    return asyncio.run(_run())


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--discover", action="store_true")
    parser.add_argument("--register", action="store_true")
    parser.add_argument("--models", type=str, default=None)
    parser.add_argument("--test", type=str, default=None)
    args = parser.parse_args()

    if args.discover:
        raise SystemExit(discover())
    if args.register:
        raise SystemExit(register(args.models))
    if args.test:
        raise SystemExit(test_model(args.test))
    parser.print_help()
    raise SystemExit(1)


if __name__ == "__main__":
    main()
