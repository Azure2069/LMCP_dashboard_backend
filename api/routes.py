"""HTTP endpoints for backend and LMCP network state."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request

from .schemas import ConnectRequest
from ..services.serial_manager import SerialManager


router = APIRouter(prefix="/api")


@router.get("/health", tags=["system"])
def health_check() -> dict[str, str]:
    """Report that the local API process is running."""
    return {"status": "ok"}


@router.get("/serial/ports", tags=["serial"])
def serial_ports() -> dict[str, list[dict[str, Any]]]:
    """List serial ports the operator can choose for the LMCP ground node."""
    return {"ports": SerialManager.available_ports()}
    

@router.get("/serial/status", tags=["serial"])
def serial_status(request: Request) -> dict[str, Any]:
    """Return the current USB and LMCP attachment status."""
    return request.app.state.serial_manager.status()


@router.post("/serial/connect", tags=["serial"])
def connect_serial(request: Request, body: ConnectRequest) -> dict[str, Any]:
    """Open the selected port and ask the board to attach the host app."""
    request.app.state.health_monitor.disconnect()
    try:
        return request.app.state.serial_manager.connect(body.port)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@router.delete("/serial/connect", tags=["serial"])
def disconnect_serial(request: Request) -> dict[str, bool]:
    """Close the active USB serial connection."""
    request.app.state.health_monitor.disconnect()
    request.app.state.serial_manager.disconnect()
    return {"connected": False}


@router.get("/network/state", tags=["network"])
def network_state(request: Request) -> dict[str, Any]:
    """Return the most recent decoded mesh-health reports."""
    return request.app.state.health_monitor.snapshot()
