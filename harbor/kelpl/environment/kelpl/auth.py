# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 KelpLedger benchmark contributors
"""Entity, role and segregation-of-duties controls (stub)."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Principal:
    actor_id: str
    entity_id: str
    roles: frozenset[str]

    def __post_init__(self):
        object.__setattr__(self, "roles", frozenset(self.roles))


class JournalWorkflow:
    def add_entity(self, entity_id: str) -> None:
        raise NotImplementedError

    def add_principal(self, principal: Principal) -> None:
        raise NotImplementedError

    def require(self, actor, entity_id: str, *roles: str) -> Principal:
        raise NotImplementedError

    def create_entry(self, actor, entity_id: str, period: str, lines: list[dict], memo: str = "") -> dict:
        raise NotImplementedError

    def review_entry(self, actor, entry_id: str) -> dict:
        raise NotImplementedError

    def post_entry(self, actor, entry_id: str, locked_check=None) -> dict:
        raise NotImplementedError

    def get_entry(self, entry_id: str) -> dict:
        raise NotImplementedError

    def posted_entries(self, entity_id: str | None = None) -> list[dict]:
        raise NotImplementedError
