# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 KelpLedger benchmark contributors
"""Daily billing, cross-period splitting and credit notes."""
import calendar
import copy
import re
from datetime import date, timedelta

from .errors import KelpError

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_PERIOD_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def _parse_date(value, label: str) -> date:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        raise KelpError("E_VALIDATION", f"{label} must be YYYY-MM-DD", 422)
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise KelpError("E_VALIDATION", f"invalid {label}", 422)


def _validate_period(period: str) -> str:
    if not isinstance(period, str) or not _PERIOD_RE.match(period):
        raise KelpError("E_VALIDATION", "period must be YYYY-MM", 422)
    return period


def _int_pos(value, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise KelpError("E_VALIDATION", f"{label} must be a positive integer", 422)
    return value


def _nonempty(value, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise KelpError("E_VALIDATION", f"{label} is required", 422)
    return value


def split_months(start: date, end: date) -> list[tuple[str, int]]:
    result = []
    cur = date(start.year, start.month, 1)
    while cur <= end:
        nxt = date(cur.year + (1 if cur.month == 12 else 0), 1 if cur.month == 12 else cur.month + 1, 1)
        seg_end = min(end, nxt - timedelta(days=1))
        seg_start = max(start, cur)
        result.append((f"{cur.year:04d}-{cur.month:02d}", (seg_end - seg_start).days + 1))
        cur = nxt
    return result


class BillingService:
    def __init__(self):
        self._invoices: dict[tuple[str, str], dict] = {}
        self._credits: dict[tuple[str, str], dict] = {}
        self._invoice_sigs: dict[tuple[str, str], tuple] = {}
        self._credit_sigs: dict[tuple[str, str], tuple] = {}

    def issue_invoice(self, entity_id, bill_id, contract_id, service_start: str, service_end: str, daily_rate: int, issued_on: str, currency: str = "USD") -> dict:
        _nonempty(entity_id, "entity_id")
        _nonempty(bill_id, "bill_id")
        _nonempty(contract_id, "contract_id")
        _nonempty(currency, "currency")
        _int_pos(daily_rate, "daily_rate")
        start = _parse_date(service_start, "service_start")
        end = _parse_date(service_end, "service_end")
        _parse_date(issued_on, "issued_on")
        if end < start:
            raise KelpError("E_VALIDATION", "service_end precedes service_start", 422)
        sig = (contract_id, service_start, service_end, daily_rate, issued_on, currency)
        key = (entity_id, bill_id)
        if key in self._invoices:
            if self._invoice_sigs.get(key) == sig:
                return copy.deepcopy(self._invoices[key])
            raise KelpError("E_DUPLICATE", "bill_id already used with different terms", 409)
        lines = []
        total = 0
        for period, days in split_months(start, end):
            amount = daily_rate * days
            lines.append({"period": period, "days": days, "amount": amount})
            total += amount
        invoice = {
            "entity_id": entity_id,
            "bill_id": bill_id,
            "contract_id": contract_id,
            "kind": "invoice",
            "service_start": service_start,
            "service_end": service_end,
            "daily_rate": daily_rate,
            "issued_on": issued_on,
            "currency": currency,
            "lines": lines,
            "total": total,
            "trace": [{"period": ln["period"], "days": ln["days"], "amount": ln["amount"]} for ln in lines],
        }
        self._invoices[key] = invoice
        self._invoice_sigs[key] = sig
        return copy.deepcopy(invoice)

    def get_invoice(self, entity_id, bill_id) -> dict:
        inv = self._invoices.get((entity_id, bill_id))
        if inv is None:
            raise KelpError("E_NOT_FOUND", "invoice not found", 404)
        return copy.deepcopy(inv)

    def issue_credit(self, entity_id, credit_id, original_bill_id, amount: int, issued_on: str) -> dict:
        _nonempty(entity_id, "entity_id")
        _nonempty(credit_id, "credit_id")
        _nonempty(original_bill_id, "original_bill_id")
        _int_pos(amount, "amount")
        _parse_date(issued_on, "issued_on")
        original = self.get_invoice(entity_id, original_bill_id)
        if amount > original["total"]:
            raise KelpError("E_VALIDATION", "credit exceeds original bill total", 422)
        sig = (original_bill_id, amount, issued_on)
        key = (entity_id, credit_id)
        if key in self._credits:
            if self._credit_sigs.get(key) == sig:
                return copy.deepcopy(self._credits[key])
            raise KelpError("E_DUPLICATE", "credit_id already used with different terms", 409)
        floors = [amount * ln["amount"] // original["total"] for ln in original["lines"]]
        residual = amount - sum(floors)
        if residual:
            idx = max(range(len(floors)), key=lambda i: (floors[i], -i))
            floors[idx] += residual
        lines = [{"period": ln["period"], "amount": floors[i]} for i, ln in enumerate(original["lines"])]
        credit = {
            "entity_id": entity_id,
            "credit_id": credit_id,
            "original_bill_id": original_bill_id,
            "contract_id": original["contract_id"],
            "kind": "credit",
            "reverses_bill_id": original_bill_id,
            "issued_on": issued_on,
            "currency": original["currency"],
            "lines": lines,
            "total": amount,
            "trace": [{"period": ln["period"], "amount": ln["amount"]} for ln in lines],
        }
        self._credits[key] = credit
        self._credit_sigs[key] = sig
        return copy.deepcopy(credit)

    def get_credit(self, entity_id, credit_id) -> dict:
        credit = self._credits.get((entity_id, credit_id))
        if credit is None:
            raise KelpError("E_NOT_FOUND", "credit not found", 404)
        return copy.deepcopy(credit)

    def billing_by_period(self, entity_id, contract_id, through_period: str | None = None) -> dict[str, int]:
        if through_period is not None:
            _validate_period(through_period)
        totals: dict[str, int] = {}
        for (ent, bill_id), inv in self._invoices.items():
            if ent != entity_id or inv["contract_id"] != contract_id:
                continue
            for ln in inv["lines"]:
                if through_period is None or ln["period"] <= through_period:
                    totals[ln["period"]] = totals.get(ln["period"], 0) + ln["amount"]
            for (cent, credit_id), credit in self._credits.items():
                if cent != entity_id or credit["original_bill_id"] != bill_id:
                    continue
                for ln in credit["lines"]:
                    if through_period is None or ln["period"] <= through_period:
                        totals[ln["period"]] = totals.get(ln["period"], 0) - ln["amount"]
        return {k: totals[k] for k in sorted(totals)}
