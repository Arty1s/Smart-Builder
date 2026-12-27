#!/usr/bin/env python3
"""Social hub browser service. Needs an X display (the image starts Xvfb)."""
from __future__ import annotations

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.dirname(HERE)
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)

import uvicorn  # noqa: E402

if __name__ == "__main__":
    uvicorn.run("app.social.server:app", host=os.getenv("SOCIAL_HOST", "0.0.0.0"), port=8100, access_log=False,
                timeout_graceful_shutdown=5)
