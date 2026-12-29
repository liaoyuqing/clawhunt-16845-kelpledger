# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 KelpLedger benchmark contributors
"""Entity, role and segregation-of-duties controls for journals."""
import copy
import re
from dataclasses import dataclass

from .errors import KelpError

_PERIOD_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def validate_period(period) -> str:
    if not isinstance(period, str) or not _PERIOD_RE.match(period):
        raise KelpError("E_VALIDATION", "period must be YYYY-MM", 422)
    return period


def validate_lines(lines) -> list[dict]:
    if not isinstance(lines, list) or not lines:
        raise KelpError("E_VALIDATION", "lines must be a non-empty list", 422)
    out = []
    total_debit = 0
    total_credit = 0
    for line in lines:
        if not isinstance(line, dict):
            raise KelpError("E_VALIDATION", "each line must be an object", 422)
        account = line.get("account")
        debit = line.get("debit", 0)
        credit = line.get("credit", 0)
        if not isinstance(account, str) or not account.strip():
            raise KelpError("E_VALIDATION", "account is required", 422)
        if isinstance(debit, bool) or not isinstance(debit, int) or debit < 0:
            raise KelpError("E_VALIDATION", "debit must be a non-negative integer", 422)
        if isinstance(credit, bool) or not isinstance(credit, int) or credit < 0:
            raise KelpError("E_VALIDATION", "credit must be a non-negative integer", 422)
        if (debit > 0) == (credit > 0):
            raise KelpError("E_VALIDATION", "a line needs exactly one positive side", 422)
        total_debit += debit
        total_credit += credit
        out.append({"account": account, "debit": debit, "credit": credit})
    if total_debit != total_credit:
        raise KelpError("E_VALIDATION", "journal is not balanced", 422)
    return out


@dataclass(frozen=True)
class Principal:
    actor_id: str
    entity_id: str
    roles: frozenset[str]

    def __post_init__(self):
        object.__setattr__(self, "roles", frozenset(self.roles))


class JournalWorkflow:
    """Maker-reviewer-poster workflow with entity isolation and SoD."""

    def __init__(self):
        self._entities: set[str] = set()
        self._principals: dict[str, Principal] = {}
        self._entries: dict[str, dict] = {}
        self._order: list[str] = []
        self._posted: list[str] = []
        self._seq = 0

    def add_entity(self, entity_id: str) -> None:
        if not isinstance(entity_id, str) or not entity_id.strip():
            raise KelpError("E_VALIDATION", "entity_id is required", 422)
        self._entities.add(entity_id)

    def add_principal(self, principal: Principal) -> None:
        if not isinstance(principal, Principal) or not principal.actor_id:
            raise KelpError("E_VALIDATION", "Principal is required", 422)
        self._principals[principal.actor_id] = principal

    def _resolve(self, actor) -> Principal:
        if isinstance(actor, Principal):
            return actor
        p = self._principals.get(actor) if isinstance(actor, str) else None
        if p is None:
            raise KelpError("E_NOT_FOUND", "principal not found", 404)
        return p

    def require(self, actor, entity_id: str, *roles: str) -> Principal:
        p = self._resolve(actor)
        if p.entity_id != entity_id:
            raise KelpError("E_NOT_FOUND", "resource not found", 404)
        if roles and not (p.roles & set(roles)):
            raise KelpError("E_FORBIDDEN", "role not permitted", 403)
        return p

    def create_entry(self, actor, entity_id: str, period: str, lines: list[dict], memo: str = "") -> dict:
        p = self.require(actor, entity_id, "maker")
        validate_period(period)
        clean = validate_lines(lines)
        self._seq += 1
        entry_id = f"JE-{self._seq:04d}"
        entry = {
            "entry_id": entry_id,
            "entity_id": entity_id,
            "period": period,
            "lines": clean,
            "memo": memo if isinstance(memo, str) else str(memo),
            "status": "draft",
            "maker": p.actor_id,
            "reviewer": None,
            "poster": None,
        }
        self._entries[entry_id] = entry
        self._order.append(entry_id)
        return copy.deepcopy(entry)

    def get_entry(self, entry_id: str) -> dict:
        entry = self._entries.get(entry_id)
        if entry is None:
            raise KelpError("E_NOT_FOUND", "entry not found", 404)
        return copy.deepcopy(entry)

    def review_entry(self, actor, entry_id: str) -> dict:
        entry = self._entries.get(entry_id)
        if entry is None:
            raise KelpError("E_NOT_FOUND", "entry not found", 404)
        p = self.require(actor, entry["entity_id"], "reviewer")
        if p.actor_id == entry["maker"]:
            raise KelpError("E_SOD", "reviewer must differ from maker", 409)
        if entry["status"] != "draft":
            raise KelpError("E_VERSION", "entry is not in draft", 409)
        entry["status"] = "reviewed"
        entry["reviewer"] = p.actor_id
        return copy.deepcopy(entry)

    def post_entry(self, actor, entry_id: str, locked_check=None) -> dict:
        entry = self._entries.get(entry_id)
        if entry is None:
            raise KelpError("E_NOT_FOUND", "entry not found", 404)
        p = self.require(actor, entry["entity_id"], "poster")
        if p.actor_id in (entry["maker"], entry["reviewer"]):
            raise KelpError("E_SOD", "poster must differ from maker and reviewer", 409)
        if entry["status"] != "reviewed":
            raise KelpError("E_VERSION", "entry is not reviewed", 409)
        if locked_check is not None and locked_check(entry["entity_id"], entry["period"]):
            raise KelpError("E_LOCKED", "period is locked", 423)
        entry["status"] = "posted"
        entry["poster"] = p.actor_id
        self._posted.append(entry_id)
        return copy.deepcopy(entry)

    def posted_entries(self, entity_id: str | None = None) -> list[dict]:
        out = []
        for eid in self._posted:
            entry = self._entries[eid]
            if entity_id is None or entry["entity_id"] == entity_id:
                out.append(copy.deepcopy(entry))
        return out
