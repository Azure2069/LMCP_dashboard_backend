"""Pydantic request and response schemas for the HTTP API."""

from pydantic import BaseModel


class ConnectRequest(BaseModel):
    """The operating-system serial port selected by the operator."""

    port: str
