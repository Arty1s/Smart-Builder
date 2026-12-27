"""Internal HTTP service around the browser. Reached only by the API container."""
from __future__ import annotations

import asyncio
import json
import secrets
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

from app.db import SessionLocal
from app.social.engine import Busy, Engine, LiveSession, Viewer
from app.social.store import service_token

engine = Engine(SessionLocal)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await engine.start()
    publisher = asyncio.create_task(engine.run_publisher())
    yield
    publisher.cancel()
    await asyncio.gather(publisher, return_exceptions=True)
    await engine.stop()


app = FastAPI(title="Social hub browser", lifespan=lifespan, docs_url=None, openapi_url=None)


def _allowed(token: str | None) -> bool:
    return bool(token) and secrets.compare_digest(token, service_token())


def require_service(x_social_token: str | None = Header(default=None)) -> None:
    if not _allowed(x_social_token):
        raise HTTPException(status_code=401, detail="Unauthorized")


class OpenSession(BaseModel):
    account_id: int
    purpose: Literal["login", "test", "finish"]
    delivery_id: int | None = None


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/session", dependencies=[Depends(require_service)])
def current_session():
    return {"session": engine.session.state() if engine.session else None}


@app.post("/session", dependencies=[Depends(require_service)])
async def open_session(body: OpenSession):
    try:
        session = await engine.open_live(body.account_id, body.purpose, body.delivery_id)
    except Busy:
        raise HTTPException(status_code=409, detail="The browser is in use. Try again in a minute.")
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return {"session": session.state()}


@app.delete("/session", dependencies=[Depends(require_service)])
async def close_session():
    if engine.session and engine.session.purpose == "publish":
        raise HTTPException(status_code=409, detail="A post is going out right now. It closes by itself.")
    await engine.close_session()
    return {"session": None}


@app.websocket("/live")
async def live(ws: WebSocket):
    if not _allowed(ws.headers.get("x-social-token")):
        await ws.close(code=4401)
        return
    await ws.accept()
    session = engine.session
    if session is None:
        await ws.close(code=4404)
        return
    viewer = await engine.add_viewer(session)
    sender = asyncio.create_task(_send(ws, session, viewer))
    receiver = asyncio.create_task(_receive(ws, session))
    try:
        await asyncio.wait({sender, receiver}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in (sender, receiver):
            task.cancel()
        await asyncio.gather(sender, receiver, return_exceptions=True)
        await engine.remove_viewer(session, viewer)
        try:
            await ws.close(code=4404 if session.closing else 1000)
        except RuntimeError:
            pass  # the other side closed first


async def _send(ws: WebSocket, session: LiveSession, viewer: Viewer) -> None:
    while not session.closing:
        await viewer.wake.wait()
        viewer.wake.clear()
        state, viewer.state = viewer.state, None
        frame, viewer.frame = viewer.frame, None
        if state:
            await ws.send_text(json.dumps(state))
        if frame:
            await ws.send_bytes(frame)


async def _receive(ws: WebSocket, session: LiveSession) -> None:
    try:
        while True:
            msg = json.loads(await ws.receive_text())
            if isinstance(msg, dict):
                await engine.handle_input(session, msg)
    except (WebSocketDisconnect, ValueError):
        return
