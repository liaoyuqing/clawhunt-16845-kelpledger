# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 KelpLedger benchmark contributors
"""Transactional outbox, at-least-once broker and idempotent consumer (stub)."""


class RelayCrash(RuntimeError):
    pass


class Outbox:
    def stage(self, tx_id: str, event_type: str, aggregate_id: str, payload: dict, event_id: str | None = None) -> dict:
        raise NotImplementedError

    def commit(self, tx_id: str) -> list[dict]:
        raise NotImplementedError

    def rollback(self, tx_id: str) -> int:
        raise NotImplementedError

    def pending(self) -> list[dict]:
        raise NotImplementedError

    def mark_relayed(self, event_id: str) -> None:
        raise NotImplementedError


class Broker:
    def publish(self, subject: str, event: dict) -> int:
        raise NotImplementedError

    def deliver(self, subject: str, consumer_id: str) -> list[dict]:
        raise NotImplementedError

    def ack(self, consumer_id: str, subject: str, seq: int) -> None:
        raise NotImplementedError


def relay(outbox: Outbox, broker: Broker, subject: str = "kelpl.ledger", crash_after: int | None = None) -> int:
    raise NotImplementedError


class Consumer:
    def __init__(self, broker: Broker, subject: str, name: str, handler):
        raise NotImplementedError

    def run_once(self) -> int:
        raise NotImplementedError
