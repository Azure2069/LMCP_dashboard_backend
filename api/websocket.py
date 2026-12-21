"""WebSocket endpoint for live LMCP events and state updates."""

from __future__ import annotations

import asyncio
import time

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ..protocol.lmcp_serial import parse_serial_line


router = APIRouter(prefix="/api")


@router.websocket("/serial/events")
async def serial_events(websocket: WebSocket) -> None:
    """Stream parsed board events and monitor state to the local UI."""
    await websocket.accept()
    serial_manager = websocket.app.state.serial_manager
    health_monitor = websocket.app.state.health_monitor
    last_status = 0.0

    try:
        while True:
            if serial_manager.status()["connected"]:
                health_monitor.poll()
            else:
                health_monitor.disconnect()

            line = await asyncio.to_thread(serial_manager.read_line, 0.25)
            if line is not None:
                event = parse_serial_line(line)
                health_monitor.handle_event(event)
                await websocket.send_json({"type": "board_event", "event": event})

            now = time.monotonic()
            if now - last_status >= 1.0:
                await websocket.send_json(
                    {
                        "type": "state",
                        "connection": serial_manager.status(),
                        "network": health_monitor.snapshot(),
                    }
                )
                last_status = now
    except WebSocketDisconnect:
        return
