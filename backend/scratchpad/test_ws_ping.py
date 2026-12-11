from fastapi import FastAPI, WebSocket
from starlette.testclient import TestClient

app = FastAPI()

@app.websocket("/ws")
async def ws(websocket: WebSocket):
    await websocket.accept()
    await websocket.send_json({"type": "event", "x": 1})
    await websocket.send_json({"type": "ping"})
    await websocket.close(code=1000)

with TestClient(app) as client:
    with client.websocket_connect("/ws") as ws:
        print("1:", ws.receive_json())
        print("2:", ws.receive_json())
        try:
            print("close:", ws.receive())
        except Exception as e:
            print("close err:", type(e).__name__, str(e))
EOF