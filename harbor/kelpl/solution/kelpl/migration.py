# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 KelpLedger benchmark contributors
"""Legacy export normalisation, dedupe, reconciliation and cutover."""
import copy
import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from .errors import KelpError


def _clean(value) -> str:
    if value is None:
        return ""
    return str(value).replace("\u00a0", " ").strip()


def parse_legacy_amount(raw) -> int:
    if isinstance(raw, bool) or raw is None:
        raise KelpError("E_VALIDATION", "amount is missing or boolean", 422)
    if isinstance(raw, int):
        return raw
    if not isinstance(raw, str):
        raise KelpError("E_VALIDATION", "amount must be text or integer", 422)
    text = re.sub(r"[\s\u00a0]", "", raw).replace(",", "")
    if not text:
        raise KelpError("E_VALIDATION", "amount is empty", 422)
    try:
        value = Decimal(text)
    except InvalidOperation:
        raise KelpError("E_VALIDATION", "invalid legacy amount", 422)
    if not value.is_finite():
        raise KelpError("E_VALIDATION", "non-finite legacy amount", 422)
    return int((value * Decimal(100)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _normalise_row(row: dict) -> dict:
    if not isinstance(row, dict):
        raise KelpError("E_VALIDATION", "bill must be an object", 422)
    bill_id = _clean(row.get("bill_id"))
    entity = _clean(row.get("entity"))
    contract_id = _clean(row.get("contract_id"))
    period = _clean(row.get("period"))
    currency = _clean(row.get("currency"))
    if not bill_id or not entity or not period:
        raise KelpError("E_VALIDATION", "bill needs bill_id, entity and period", 422)
    amount = parse_legacy_amount(row.get("amount_nvarchar"))
    return {
        "bill_id": bill_id,
        "entity": entity,
        "contract_id": contract_id,
        "period": period,
        "amount_minor": amount,
        "currency": currency,
        "batch": _clean(row.get("batch")),
        "status": _clean(row.get("status")),
    }


def _signature(bill: dict) -> tuple:
    return (bill["entity"], bill["contract_id"], bill["period"], bill["amount_minor"], bill["currency"])


def dedupe_bills(rows: list[dict]) -> dict:
    if not isinstance(rows, list):
        raise KelpError("E_VALIDATION", "rows must be a list", 422)
    kept: dict[str, dict] = {}
    order: list[str] = []
    identical = 0
    conflicts = []
    for row in rows:
        bill = _normalise_row(row)
        bid = bill["bill_id"]
        if bid not in kept:
            kept[bid] = bill
            order.append(bid)
        elif _signature(kept[bid]) == _signature(bill):
            identical += 1
        else:
            conflicts.append({"bill_id": bid, "kept": copy.deepcopy(kept[bid]), "ignored": bill})
    return {
        "bills": [kept[bid] for bid in order],
        "identical_duplicates": identical,
        "conflicts": conflicts,
    }


def migrate(legacy: dict, dry_run: bool = False) -> dict:
    if not isinstance(legacy, dict):
        raise KelpError("E_VALIDATION", "legacy export must be an object", 422)
    deduped = dedupe_bills(legacy.get("bills", []))
    inflight = sorted({_clean(x) for x in legacy.get("inflight_batches", []) if _clean(x)})
    inflight_set = set(inflight)
    loaded: dict[str, dict] = {}
    quarantined = []
    for bill in deduped["bills"]:
        if bill["batch"] in inflight_set:
            quarantined.append({"bill_id": bill["bill_id"], "entity": bill["entity"], "period": bill["period"], "batch": bill["batch"], "reason": "inflight_batch"})
            continue
        if bill["status"] != "posted":
            quarantined.append({"bill_id": bill["bill_id"], "entity": bill["entity"], "period": bill["period"], "batch": bill["batch"], "reason": f"status_{bill['status'] or 'missing'}"})
            continue
        key = f"{bill['entity']}|{bill['period']}"
        slot = loaded.setdefault(key, {"entity_id": bill["entity"], "period": bill["period"], "count": 0, "total_minor": 0, "bills": []})
        slot["count"] += 1
        slot["total_minor"] += bill["amount_minor"]
        slot["bills"].append({"bill_id": bill["bill_id"], "contract_id": bill["contract_id"], "amount_minor": bill["amount_minor"], "currency": bill["currency"]})
    tb = {}
    raw_tb = legacy.get("trial_balances", {})
    if not isinstance(raw_tb, dict):
        raise KelpError("E_VALIDATION", "trial_balances must be an object", 422)
    for raw_key, values in raw_tb.items():
        parts = str(raw_key).split("|", 1)
        if len(parts) != 2:
            raise KelpError("E_VALIDATION", "trial balance key must be entity|period", 422)
        key = f"{_clean(parts[0])}|{_clean(parts[1])}"
        if not isinstance(values, dict):
            raise KelpError("E_VALIDATION", "trial balance value must be an object", 422)
        recv = values.get("receivable_debit", 0)
        rev = values.get("revenue_credit", 0)
        for label, value in (("receivable_debit", recv), ("revenue_credit", rev)):
            if isinstance(value, bool) or not isinstance(value, int):
                raise KelpError("E_VALIDATION", f"{label} must be an integer", 422)
        tb[key] = {"receivable_debit": recv, "revenue_credit": rev}
    reconciliation = []
    mismatch_count = 0
    for key in sorted(set(loaded) | set(tb)):
        actual = loaded.get(key, {}).get("total_minor", 0)
        expected_recv = tb.get(key, {}).get("receivable_debit", 0)
        expected_rev = tb.get(key, {}).get("revenue_credit", 0)
        ok = actual == expected_recv == expected_rev
        if not ok:
            mismatch_count += 1
        reconciliation.append({
            "key": key,
            "loaded_minor": actual,
            "expected_receivable_debit": expected_recv,
            "expected_revenue_credit": expected_rev,
            "status": "match" if ok else "mismatch",
        })
    approved = mismatch_count == 0 and len(deduped["conflicts"]) == 0
    return {
        "loaded": {k: loaded[k] for k in sorted(loaded)},
        "quarantined": quarantined,
        "quarantine_count": len(quarantined),
        "inflight_batches": inflight,
        "identical_duplicates": deduped["identical_duplicates"],
        "conflicts": copy.deepcopy(deduped["conflicts"]),
        "reconciliation": reconciliation,
        "mismatch_count": mismatch_count,
        "cutover_state": "approved" if approved else "refused",
        "legacy_mode": "read_only",
        "dry_run": bool(dry_run),
    }


def legacy_write(mode: str = "read_only") -> None:
    raise KelpError("E_LEGACY_READ_ONLY", "legacy site is read-only after freeze", 403)


class MigrationService:
    def parse_amount(self, raw) -> int:
        return parse_legacy_amount(raw)

    def dedupe(self, rows: list[dict]) -> dict:
        return dedupe_bills(rows)

    def migrate(self, legacy: dict, dry_run: bool = False) -> dict:
        return migrate(legacy, dry_run=dry_run)

    def legacy_write(self, mode: str = "read_only") -> None:
        legacy_write(mode)
