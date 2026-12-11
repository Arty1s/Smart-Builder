from fastapi import FastAPI, WebSocket
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

app = FastAPI()

@app.websocket("/ws")
async def ws(websocket: WebSocket):
    await websocket.accept()
    await websocket.close(code=4401)

with TestClient(app) as client:
    try:
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
        print("no exception")
    except WebSocketDisconnect as e:
        print("disconnect code:", e.code)
