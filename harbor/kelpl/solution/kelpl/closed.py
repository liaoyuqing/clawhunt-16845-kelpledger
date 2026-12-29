# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 KelpLedger benchmark contributors
"""FX conversion, intercompany elimination, close and trial balance."""
import copy
from decimal import Decimal, ROUND_HALF_UP

from .auth import validate_lines, validate_period
from .errors import KelpError


def _require_int(value, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise KelpError("E_VALIDATION", f"{label} must be an integer", 422)
    return value


def convert(amount_minor: int, rate_micro: int) -> int:
    _require_int(amount_minor, "amount_minor")
    _require_int(rate_micro, "rate_micro")
    if rate_micro <= 0:
        raise KelpError("E_VALIDATION", "rate_micro must be positive", 422)
    value = (Decimal(amount_minor) * Decimal(rate_micro) / Decimal(1_000_000)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return int(value)


def fx_settlement(amount_minor: int, locked_rate_micro: int, settled_reporting_minor: int) -> dict:
    _require_int(settled_reporting_minor, "settled_reporting_minor")
    converted = convert(amount_minor, locked_rate_micro)
    diff = settled_reporting_minor - converted
    kind = "gain" if diff > 0 else ("loss" if diff < 0 else "none")
    return {
        "converted": converted,
        "settled": settled_reporting_minor,
        "fx_diff": diff,
        "kind": kind,
    }


def eliminate(entries: list[dict]) -> dict:
    if not isinstance(entries, list):
        raise KelpError("E_VALIDATION", "entries must be a list", 422)
    pairs: dict[str, dict] = {}
    ic_rows = []
    external = []
    for item in entries:
        if not isinstance(item, dict):
            raise KelpError("E_VALIDATION", "entry must be an object", 422)
        entity = item.get("entity_id")
        counterparty = item.get("counterparty_id")
        account = item.get("account")
        for value, label in ((entity, "entity_id"), (counterparty, "counterparty_id"), (account, "account")):
            if not isinstance(value, str) or not value.strip():
                raise KelpError("E_VALIDATION", f"{label} is required", 422)
        converted = convert(item.get("amount_minor"), item.get("rate_micro"))
        if not item.get("intercompany"):
            external.append({"entity_id": entity, "counterparty_id": counterparty, "account": account, "amount": converted})
            continue
        if entity == counterparty:
            raise KelpError("E_VALIDATION", "intercompany entity equals counterparty", 422)
        pair = "|".join(sorted([entity, counterparty]))
        slot = pairs.setdefault(pair, {"directions": {}})
        slot["directions"][entity] = slot["directions"].get(entity, 0) + converted
        ic_rows.append({"entity_id": entity, "counterparty_id": counterparty, "account": account, "amount": converted})
    pair_list = []
    for pair in sorted(pairs):
        directions = pairs[pair]["directions"]
        values = list(directions.values())
        if len(values) != 2 or values[0] != values[1]:
            raise KelpError("E_RECON", f"intercompany pair {pair} does not reconcile", 409)
        pair_list.append({"pair": pair, "total": values[0], "directions": dict(sorted(directions.items())), "matched": True})
    eliminations = [
        {"entity_id": r["entity_id"], "counterparty_id": r["counterparty_id"], "account": r["account"], "amount": -r["amount"]}
        for r in ic_rows
    ]
    return {
        "pairs": pair_list,
        "eliminations": eliminations,
        "external_retained": external,
        "eliminated_total": sum(r["amount"] for r in ic_rows),
    }


class CloseService:
    def __init__(self, journal):
        self.journal = journal
        self._locked: dict[str, set[str]] = {}
        self._adjustments: list[dict] = []
        self._adj_seq = 0

    def lock(self, actor, entity_id: str, period: str) -> dict:
        validate_period(period)
        p = self.journal.require(actor, entity_id, "closer", "admin")
        locked = self._locked.setdefault(entity_id, set())
        if period in locked:
            raise KelpError("E_VERSION", "period already locked", 409)
        locked.add(period)
        return {"entity_id": entity_id, "period": period, "locked": True, "locked_by": p.actor_id}

    def is_locked(self, entity_id: str, period: str) -> bool:
        return period in self._locked.get(entity_id, set())

    def assert_open(self, entity_id: str, period: str) -> None:
        validate_period(period)
        if self.is_locked(entity_id, period):
            raise KelpError("E_LOCKED", "period is locked", 423)

    def post_adjustment(self, actor, entity_id: str, locked_period: str, open_period: str, lines: list[dict], memo: str = "", reverses: str | None = None) -> dict:
        validate_period(locked_period)
        validate_period(open_period)
        p = self.journal.require(actor, entity_id, "poster")
        if locked_period not in self._locked.get(entity_id, set()):
            raise KelpError("E_VALIDATION", "locked_period is not locked", 422)
        if open_period <= locked_period:
            raise KelpError("E_VALIDATION", "open_period must follow locked_period", 422)
        if self.is_locked(entity_id, open_period):
            raise KelpError("E_LOCKED", "open_period is locked", 423)
        clean = validate_lines(lines)
        self._adj_seq += 1
        record = {
            "adjustment_id": f"ADJ-{self._adj_seq:04d}",
            "entity_id": entity_id,
            "booked_period": open_period,
            "locked_period": locked_period,
            "actor": p.actor_id,
            "lines": clean,
            "memo": memo if isinstance(memo, str) else str(memo),
            "reverses": reverses,
            "balanced": True,
        }
        self._adjustments.append(record)
        return copy.deepcopy(record)

    def trial_balance(self, entity_id: str, through_period: str) -> dict:
        validate_period(through_period)
        accounts: dict[str, dict] = {}
        def add(lines):
            for line in lines:
                slot = accounts.setdefault(line["account"], {"debit": 0, "credit": 0})
                slot["debit"] += line["debit"]
                slot["credit"] += line["credit"]
        for entry in self.journal.posted_entries(entity_id):
            if entry["period"] <= through_period:
                add(entry["lines"])
        for adj in self._adjustments:
            if adj["entity_id"] == entity_id and adj["booked_period"] <= through_period:
                add(adj["lines"])
        total_debit = sum(v["debit"] for v in accounts.values())
        total_credit = sum(v["credit"] for v in accounts.values())
        return {
            "entity_id": entity_id,
            "through_period": through_period,
            "accounts": {k: {"debit": accounts[k]["debit"], "credit": accounts[k]["credit"], "net": accounts[k]["debit"] - accounts[k]["credit"]} for k in sorted(accounts)},
            "total_debit": total_debit,
            "total_credit": total_credit,
            "balanced": total_debit == total_credit,
        }
