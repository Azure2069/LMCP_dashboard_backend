"""Parse the text events emitted by LMCP's USB application link."""

from __future__ import annotations

from typing import Any


DECIMAL_FIELDS = {
    "id",
    "node",
    "peer",
    "from",
    "to",
    "seq",
    "lost",
    "every",
    "lease",
    "ms",
    "status",
}
HEX_FIELDS = {"net", "topic"}


def parse_serial_line(line: str) -> dict[str, Any]:
    """Return a JSON-safe event for one line from the LMCP board.

    Data remains hexadecimal text so the event can be sent through the API as
    JSON without guessing an application-specific encoding.
    """
    if not line.startswith("LMCP "):
        return {"type": "board_log", "message": line, "raw": line}

    words = line.split()
    if len(words) < 2:
        return {"type": "board_log", "message": line, "raw": line}

    kind = words[1].lower()
    fields: dict[str, Any] = {}
    positional: list[str] = []
    for word in words[2:]:
        if "=" not in word:
            positional.append(word)
            continue
        key, value = word.split("=", 1)
        if key in DECIMAL_FIELDS:
            try:
                fields[key] = int(value, 10)
            except ValueError:
                fields[key] = value
        elif key in HEX_FIELDS:
            try:
                fields[key] = int(value, 16)
            except ValueError:
                fields[key] = value
        else:
            fields[key] = value

    if kind == "error" and positional:
        fields["reason"] = positional[0]

    if "data" in fields:
        data = fields.pop("data")
        try:
            fields["data_hex"] = bytes.fromhex(data).hex()
        except (TypeError, ValueError):
            fields["data_hex"] = None
            fields["data_error"] = "invalid hexadecimal payload"

    return {"type": kind, "fields": fields, "raw": line}
