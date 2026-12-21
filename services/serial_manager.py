"""Manage the dashboard's single USB connection to an LMCP node."""

from __future__ import annotations

import time
from threading import Lock
from typing import Any, Optional

import serial
from serial.tools import list_ports

from ..protocol.lmcp_serial import parse_serial_line
from .serial_link import SerialLink


class SerialManager:
    """Own one serial link and keep a small view of its attachment state."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._link: Optional[SerialLink] = None
        self._port: Optional[str] = None
        self._attached = False
        self._node_id: Optional[int] = None
        self._network_id: Optional[str] = None
        self._next_attach_at = 0.0

    @staticmethod
    def available_ports() -> list[dict[str, Any]]:
        """Return serial ports currently reported by the operating system."""
        return [
            {
                "port": port.device,
                "description": port.description or "Serial port",
                "hardware_id": port.hwid or "",
            }
            for port in list_ports.comports()
        ]

    def connect(self, port: str) -> dict[str, Any]:
        """Open one listed port and send the LMCP attach request."""
        if not port:
            raise ValueError("a serial port must be selected")
        if port not in {item["port"] for item in self.available_ports()}:
            raise ValueError("the selected serial port is not currently available")

        self.disconnect()
        try:
            link = SerialLink(port)
            link.send_line("LMCP ATTACH")
        except (serial.SerialException, OSError, RuntimeError, ValueError) as error:
            if "link" in locals():
                link.close()
            raise RuntimeError(f"could not connect to {port}: {error}") from error

        with self._lock:
            self._link = link
            self._port = port
            self._attached = False
            self._node_id = None
            self._network_id = None
            self._next_attach_at = time.monotonic() + 3.0
        return self.status()

    def disconnect(self) -> None:
        """Close the current serial link, if one is open."""
        with self._lock:
            link = self._link
            self._link = None
            self._port = None
            self._attached = False
            self._node_id = None
            self._network_id = None
            self._next_attach_at = 0.0
        if link is not None:
            link.close()

    def status(self) -> dict[str, Any]:
        """Return connection and LMCP attachment state for the API."""
        with self._lock:
            link = self._link
            connected = link is not None and link.is_open and link.error is None
            return {
                "connected": connected,
                "port": self._port if connected else None,
                "attached": self._attached if connected else False,
                "node_id": self._node_id if connected else None,
                "network_id": self._network_id if connected else None,
                "error": str(link.error) if link is not None and link.error is not None else None,
            }

    def send_line(self, line: str) -> None:
        """Send one LMCP application-link command over the active connection."""
        with self._lock:
            link = self._link
        if link is None or not link.is_open or link.error is not None:
            raise RuntimeError("no working LMCP serial connection is open")
        link.send_line(line)

    def read_line(self, timeout: Optional[float] = None) -> Optional[str]:
        """Read the next board line and update attachment details when present."""
        self._retry_attach_if_due()
        with self._lock:
            link = self._link
        if link is None:
            return None
        line = link.read_line(timeout)
        if line is not None:
            self._update_attachment(line)
        return line

    def _update_attachment(self, line: str) -> None:
        event = parse_serial_line(line)
        if event["type"] == "board_log":
            if event["message"].startswith("LMCP: ready as"):
                with self._lock:
                    self._attached = False
                    self._node_id = None
                    self._network_id = None
                    self._next_attach_at = time.monotonic()
            return
        if event["type"] != "attached":
            return

        fields = event["fields"]
        node_id = fields.get("node")
        network_value = fields.get("net")
        if not isinstance(node_id, int) or not isinstance(network_value, int):
            return

        with self._lock:
            self._attached = True
            self._node_id = node_id
            self._network_id = f"{network_value:04x}"
            self._next_attach_at = 0.0

    def _retry_attach_if_due(self) -> None:
        with self._lock:
            link = self._link
            if (link is None or not link.is_open or link.error is not None or self._attached
                    or time.monotonic() < self._next_attach_at):
                return
            self._next_attach_at = time.monotonic() + 3.0
        try:
            link.send_line("LMCP ATTACH")
        except (serial.SerialException, OSError, RuntimeError):
            # The next status update will expose the transport error.
            return


serial_manager = SerialManager()
