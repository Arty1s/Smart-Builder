import os, sys
ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("JWT_SECRET", "test-secret-key-xxxxxxxxxxxxxxxxxxxxxxxx")
os.environ.setdefault("CREDENTIALS_KEY", "t7XE1fKUhd70eoUdZcDNA-fK9FPbgowRRydwqR_FIPU=")
os.environ.setdefault("ALLOW_DEV_DEFAULTS", "true")
from app.main import app
import app.api.ws as ws_mod
app.include_router(ws_mod.router)
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
with TestClient(app) as client:
    try:
        with client.websocket_connect("/api/v1/executions/1/events/ws") as ws:
            ws.receive_json()
        print("no disconnect")
    except WebSocketDisconnect as e:
        print("code", e.code)
