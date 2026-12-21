"""Create the FastAPI application and connect its layers."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI

from .api.routes import router as http_router
from .api.websocket import router as websocket_router
from .services.health_monitor import HealthMonitor
from .services.serial_manager import SerialManager


def create_app() -> FastAPI:
    """Build the API app and its process-wide serial/monitor services."""
    serial_manager = SerialManager()
    health_monitor = HealthMonitor(serial_manager.send_line)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        """Close the serial connection cleanly when the API process exits."""
        try:
            yield
        finally:
            app.state.health_monitor.disconnect()
            app.state.serial_manager.disconnect()

    app = FastAPI(
        title="LMCP Ground Station API",
        version="0.1.0",
        description="Local API for the offline LMCP ground-station web interface.",
        lifespan=lifespan,
    )
    app.state.serial_manager = serial_manager
    app.state.health_monitor = health_monitor
    app.include_router(http_router)
    app.include_router(websocket_router)
    return app


app = create_app()
