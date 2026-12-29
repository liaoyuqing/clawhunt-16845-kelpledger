# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 KelpLedger benchmark contributors
"""Transactional outbox, at-least-once broker and idempotent consumer."""
import copy

from .errors import KelpError


class RelayCrash(RuntimeError):
    """Raised by relay to simulate a crash between publish and marker update."""


class Outbox:
    def __init__(self):
        self._staged: dict[str, list[dict]] = {}
        self._events: list[dict] = []
        self._relayed: set[str] = set()
        self._ids: set[str] = set()
        self._seq = 0

    def stage(self, tx_id: str, event_type: str, aggregate_id: str, payload: dict, event_id: str | None = None) -> dict:
        if not isinstance(tx_id, str) or not tx_id.strip():
            raise KelpError("E_VALIDATION", "tx_id is required", 422)
        if not isinstance(event_type, str) or not event_type.strip():
            raise KelpError("E_VALIDATION", "event_type is required", 422)
        if not isinstance(aggregate_id, str) or not aggregate_id.strip():
            raise KelpError("E_VALIDATION", "aggregate_id is required", 422)
        if not isinstance(payload, dict):
            raise KelpError("E_VALIDATION", "payload must be an object", 422)
        if event_id is None:
            self._seq += 1
            event_id = f"evt-{self._seq:04d}"
        elif not isinstance(event_id, str) or not event_id.strip():
            raise KelpError("E_VALIDATION", "event_id must be a non-empty string", 422)
        if event_id in self._ids:
            raise KelpError("E_DUPLICATE", "event_id already staged", 409)
        event = {"event_id": event_id, "type": event_type, "aggregate_id": aggregate_id, "payload": copy.deepcopy(payload)}
        self._ids.add(event_id)
        self._staged.setdefault(tx_id, []).append(event)
        return copy.deepcopy(event)

    def commit(self, tx_id: str) -> list[dict]:
        events = self._staged.pop(tx_id, None)
        if events is None:
            raise KelpError("E_NOT_FOUND", "transaction not staged", 404)
        self._events.extend(events)
        return copy.deepcopy(events)

    def rollback(self, tx_id: str) -> int:
        events = self._staged.pop(tx_id, None)
        if events is None:
            raise KelpError("E_NOT_FOUND", "transaction not staged", 404)
        for ev in events:
            self._ids.discard(ev["event_id"])
        return len(events)

    def pending(self) -> list[dict]:
        return [copy.deepcopy(ev) for ev in self._events if ev["event_id"] not in self._relayed]

    def mark_relayed(self, event_id: str) -> None:
        if event_id not in self._ids:
            raise KelpError("E_NOT_FOUND", "event not found", 404)
        self._relayed.add(event_id)


class Broker:
    def __init__(self):
        self._streams: dict[str, list[dict]] = {}
        self._acked: dict[tuple[str, str], set[int]] = {}

    def publish(self, subject: str, event: dict) -> int:
        if not isinstance(subject, str) or not subject.strip():
            raise KelpError("E_VALIDATION", "subject is required", 422)
        stream = self._streams.setdefault(subject, [])
        seq = len(stream) + 1
        stream.append({"seq": seq, "subject": subject, "event": copy.deepcopy(event)})
        return seq

    def deliver(self, subject: str, consumer_id: str) -> list[dict]:
        acked = self._acked.setdefault((consumer_id, subject), set())
        return [copy.deepcopy(m) for m in self._streams.get(subject, []) if m["seq"] not in acked]

    def ack(self, consumer_id: str, subject: str, seq: int) -> None:
        self._acked.setdefault((consumer_id, subject), set()).add(seq)


def relay(outbox: Outbox, broker: Broker, subject: str = "kelpl.ledger", crash_after: int | None = None) -> int:
    published = 0
    for event in outbox.pending():
        broker.publish(subject, event)
        published += 1
        if crash_after is not None and published >= crash_after:
            raise RelayCrash(f"simulated relay crash after {published} publish(es)")
        outbox.mark_relayed(event["event_id"])
    return published


class Consumer:
    def __init__(self, broker: Broker, subject: str, name: str, handler):
        self.broker = broker
        self.subject = subject
        self.name = name
        self.handler = handler
        self._processed: set[str] = set()
        self.calls: list[str] = []

    def run_once(self) -> int:
        delivered = 0
        for message in self.broker.deliver(self.subject, self.name):
            event = message["event"]
            event_id = event.get("event_id") if isinstance(event, dict) else None
            if not isinstance(event_id, str) or not event_id:
                raise KelpError("E_VALIDATION", "event_id is required", 422)
            if event_id not in self._processed:
                self.handler(copy.deepcopy(event))
                self._processed.add(event_id)
                self.calls.append(event_id)
                delivered += 1
            self.broker.ack(self.name, self.subject, message["seq"])
        return delivered
