"""Decode LMCP's version 1 network-health report payload."""

from __future__ import annotations

import struct
from dataclasses import dataclass


HEALTH_REPORT_VERSION = 1
HEALTH_FIXED_SIZE = 43
HEALTH_MAX_SIZE = 219
COUNTER_NAMES = (
    "sent",
    "received",
    "forwarded",
    "security_drops",
    "other_drops",
    "route_discoveries",
    "discovery_failures",
    "airtime_ms",
    "channel_busy",
)


@dataclass(frozen=True)
class HealthRoute:
    destination_id: int
    next_hop_id: int
    hop_count: int


@dataclass(frozen=True)
class HealthNeighbour:
    node_id: int
    packets_heard: int
    rssi_total: int
    snr_total_quarter_db: int
    lowest_snr_quarter_db: int
    seconds_since_last_heard: int
    hop_sends: int
    hop_transmissions: int
    hop_failures: int


@dataclass(frozen=True)
class HealthReport:
    version: int
    uptime_seconds: int
    counters: dict[str, int]
    routes: tuple[HealthRoute, ...]
    neighbours: tuple[HealthNeighbour, ...]


def parse_health_report(data: bytes) -> HealthReport:
    """Decode a report payload or raise ``ValueError`` if it is malformed."""
    if not HEALTH_FIXED_SIZE <= len(data) <= HEALTH_MAX_SIZE:
        raise ValueError("health report has an invalid size")
    if data[0] != HEALTH_REPORT_VERSION:
        raise ValueError("unsupported health report version")

    uptime = struct.unpack_from(">I", data, 1)[0]
    values = struct.unpack_from(">9I", data, 5)
    counters = dict(zip(COUNTER_NAMES, values))

    offset = 41
    route_count = data[offset]
    offset += 1
    routes: list[HealthRoute] = []
    for _ in range(route_count):
        if offset + 5 > len(data):
            raise ValueError("health report ends inside the route list")
        destination, next_hop, hops = struct.unpack_from(">HHB", data, offset)
        routes.append(HealthRoute(destination, next_hop, hops))
        offset += 5

    if offset >= len(data):
        raise ValueError("health report has no neighbour count")
    neighbour_count = data[offset]
    offset += 1
    if len(data) - offset != 29 * neighbour_count:
        raise ValueError("health report has an invalid neighbour list size")

    neighbours: list[HealthNeighbour] = []
    for _ in range(neighbour_count):
        values = struct.unpack_from(">HIiibHIII", data, offset)
        neighbours.append(HealthNeighbour(*values))
        offset += 29

    return HealthReport(
        version=data[0],
        uptime_seconds=uptime,
        counters=counters,
        routes=tuple(routes),
        neighbours=tuple(neighbours),
    )
