"""Collect health reports from the local node and its LMCP peers."""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass
from typing import Any, Callable, Optional

from ..models.health_report import HealthReport, parse_health_report


HEALTH_TOPIC = "lmcp.health"
HEALTH_TOPIC_ID = 0x1558
DEFAULT_INTERVAL_SECONDS = 10.0
SUBSCRIPTION_REFUSED = 3


@dataclass
class NodeHealth:
    node_id: int
    name: str
    report: Optional[HealthReport] = None
    report_received_at: Optional[float] = None
    updates_received: int = 0
    updates_lost: int = 0


@dataclass
class SubscriptionState:
    state: str = "new"
    asked_at: float = 0.0
    retry_at: float = 0.0


class HealthMonitor:
    """Manage health requests and keep the most recent report per node."""

    def __init__(
        self,
        send_line: Callable[[str], None],
        interval_seconds: float = DEFAULT_INTERVAL_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if interval_seconds <= 0:
            raise ValueError("the health interval must be greater than zero")
        self._send_line = send_line
        self.interval_seconds = interval_seconds
        self._clock = clock
        self.attached = False
        self.own_node_id: Optional[int] = None
        self.network_id: Optional[str] = None
        self.admin_required = False
        self.last_error: Optional[str] = None
        self._names_pending = False
        self._next_health_at = 0.0
        self.nodes: dict[int, NodeHealth] = {}
        self.subscriptions: dict[int, SubscriptionState] = {}

    def handle_event(self, event: dict[str, Any]) -> None:
        """Update monitoring state from a parsed LMCP serial event."""
        now = self._clock()
        kind = event.get("type")
        fields = event.get("fields", {})

        if kind == "board_log" and str(event.get("message", "")).startswith("LMCP: ready as"):
            self.attached = False
            self._names_pending = False
        elif kind == "attached":
            self._attached(fields, now)
        elif kind == "name":
            self._add_name(fields)
        elif kind == "ok" and self._names_pending:
            self._names_pending = False
        elif kind == "health":
            self._accept_report(fields.get("node"), fields.get("data_hex"), now)
        elif kind == "publish" and fields.get("topic") == HEALTH_TOPIC_ID:
            node_id = fields.get("from")
            if isinstance(node_id, int):
                node = self._node(node_id)
                node.updates_received += 1
                node.updates_lost = int(fields.get("lost", 0))
                self._accept_report(node_id, fields.get("data_hex"), now)
                self.subscriptions.setdefault(node_id, SubscriptionState()).state = "active"
        elif kind == "subscribed" and fields.get("topic") == HEALTH_TOPIC_ID:
            node_id = fields.get("from")
            if isinstance(node_id, int):
                self.subscriptions.setdefault(node_id, SubscriptionState()).state = "active"
                self._node(node_id).updates_lost = 0
        elif kind == "refused" and fields.get("topic") == HEALTH_TOPIC_ID:
            if fields.get("status") == SUBSCRIPTION_REFUSED:
                self.admin_required = True
                for subscription in self.subscriptions.values():
                    subscription.state = "refused"
        elif kind == "ended" and fields.get("topic") == HEALTH_TOPIC_ID:
            node_id = fields.get("from")
            if isinstance(node_id, int):
                subscription = self.subscriptions.setdefault(node_id, SubscriptionState())
                subscription.state = "ended"
                subscription.retry_at = now + self.interval_seconds
        elif kind == "error":
            self.last_error = str(fields.get("reason", "board command failed"))

    def disconnect(self) -> None:
        """Mark the serial link as detached while retaining the latest reports."""
        self.attached = False
        self._names_pending = False

    def poll(self) -> None:
        """Send due local-health requests and peer subscriptions."""
        now = self._clock()
        if not self.attached:
            return
        try:
            if now >= self._next_health_at:
                self._send_line("LMCP HEALTH")
                self._next_health_at = now + self.interval_seconds

            if self.admin_required:
                return

            lease_ms = int(self.interval_seconds * 6 * 1000)
            for node_id, subscription in self.subscriptions.items():
                if subscription.state == "refused":
                    continue
                quiet = (
                    subscription.state == "active"
                    and self.nodes[node_id].report_received_at is not None
                    and now - self.nodes[node_id].report_received_at > 3 * self.interval_seconds
                )
                due = subscription.state == "new" or (
                    subscription.state == "ended" and now >= subscription.retry_at
                )
                stuck = subscription.state == "asked" and now - subscription.asked_at > 6 * self.interval_seconds
                if due or quiet or stuck:
                    self._send_line(
                        f"LMCP SUBSCRIBE to={node_id} topic={HEALTH_TOPIC} "
                        f"every={int(self.interval_seconds * 1000)} lease={lease_ms}"
                    )
                    subscription.state = "asked"
                    subscription.asked_at = now
        except (OSError, RuntimeError, ValueError) as error:
            self.last_error = str(error)

    def snapshot(self) -> dict[str, Any]:
        """Return JSON-safe monitoring state for the API and browser."""
        now = self._clock()
        nodes = []
        for node_id, node in sorted(self.nodes.items()):
            report_age = (
                None if node.report_received_at is None else max(0.0, now - node.report_received_at)
            )
            subscription = self.subscriptions.get(node_id)
            nodes.append(
                {
                    "node_id": node_id,
                    "name": node.name,
                    "report_age_seconds": report_age,
                    "updates_received": node.updates_received,
                    "updates_lost": node.updates_lost,
                    "subscription": subscription.state if subscription else "local",
                    "report": asdict(node.report) if node.report is not None else None,
                }
            )
        return {
            "attached": self.attached,
            "own_node_id": self.own_node_id,
            "network_id": self.network_id,
            "interval_seconds": self.interval_seconds,
            "admin_required": self.admin_required,
            "last_error": self.last_error,
            "nodes": nodes,
        }

    def _attached(self, fields: dict[str, Any], now: float) -> None:
        node_id = fields.get("node")
        network_value = fields.get("net")
        if not isinstance(node_id, int):
            self.last_error = "LMCP ATTACHED event did not include a valid node ID"
            return

        changed_node = self.own_node_id is not None and self.own_node_id != node_id
        if changed_node:
            self.nodes.clear()
            self.subscriptions.clear()
        self.attached = True
        self.own_node_id = node_id
        self.network_id = f"{network_value:04x}" if isinstance(network_value, int) else None
        self.admin_required = False
        self.last_error = None
        self._next_health_at = now
        self._node(node_id, "Ground station")
        self._names_pending = True
        try:
            self._send_line("LMCP NAMES?")
        except (OSError, RuntimeError, ValueError) as error:
            self.last_error = str(error)

    def _add_name(self, fields: dict[str, Any]) -> None:
        node_id = fields.get("id")
        name = fields.get("name")
        if not isinstance(node_id, int) or not isinstance(name, str):
            return
        self._node(node_id, name)
        if node_id != self.own_node_id:
            self.subscriptions.setdefault(node_id, SubscriptionState())

    def _node(self, node_id: int, name: Optional[str] = None) -> NodeHealth:
        node = self.nodes.get(node_id)
        if node is None:
            node = self.nodes[node_id] = NodeHealth(node_id, name or f"node {node_id}")
        elif name:
            node.name = name
        return node

    def _accept_report(self, node_id: Any, data_hex: Any, now: float) -> None:
        if not isinstance(node_id, int) or not isinstance(data_hex, str):
            self.last_error = "health report event is missing its node ID or payload"
            return
        try:
            report = parse_health_report(bytes.fromhex(data_hex))
        except (ValueError, TypeError) as error:
            self.last_error = f"invalid health report from node {node_id}: {error}"
            return
        node = self._node(node_id)
        node.report = report
        node.report_received_at = now
        self.last_error = None
