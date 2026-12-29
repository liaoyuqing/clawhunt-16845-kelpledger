# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 KelpLedger benchmark contributors
"""Revenue recognition, deferred rollforward and variable consideration."""
import calendar
import copy
import json
import re
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from .errors import KelpError

_PERIOD_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def _validate_period(period: str) -> str:
    if not isinstance(period, str) or not _PERIOD_RE.match(period):
        raise KelpError("E_VALIDATION", "period must be YYYY-MM", 422)
    return period


def _period_bounds(period: str) -> tuple[date, date]:
    _validate_period(period)
    year, month = int(period[:4]), int(period[5:])
    last = calendar.monthrange(year, month)[1]
    return date(year, month, 1), date(year, month, last)


def _require_int(value, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise KelpError("E_VALIDATION", f"{label} must be an integer", 422)
    return value


def utc_period(timestamp: str) -> str:
    if not isinstance(timestamp, str):
        raise KelpError("E_VALIDATION", "timestamp must be ISO 8601 with offset", 422)
    try:
        dt = datetime.fromisoformat(timestamp)
    except ValueError:
        raise KelpError("E_VALIDATION", "invalid timestamp", 422)
    if dt.tzinfo is None:
        raise KelpError("E_VALIDATION", "timestamp must include a UTC offset", 422)
    dt = dt.astimezone(timezone.utc)
    return f"{dt.year:04d}-{dt.month:02d}"


def _target_cumulative(amount: int, method: str, evidence: dict, period_end: date) -> int:
    ev = evidence or {}
    if method == "point":
        delivery = ev.get("delivery_date")
        if delivery is None:
            return 0
        if not isinstance(delivery, str):
            raise KelpError("E_VALIDATION", "delivery_date must be ISO 8601", 422)
        try:
            dt = datetime.fromisoformat(delivery)
        except ValueError:
            raise KelpError("E_VALIDATION", "invalid delivery_date", 422)
        if dt.tzinfo is None:
            raise KelpError("E_VALIDATION", "delivery_date must include a UTC offset", 422)
        return amount if dt.astimezone(timezone.utc).date() <= period_end else 0
    if method == "progress":
        progress = ev.get("progress")
        if progress is None:
            return 0
        if isinstance(progress, bool):
            raise KelpError("E_VALIDATION", "progress must be a number", 422)
        try:
            pct = Decimal(str(progress))
        except (InvalidOperation, ValueError):
            raise KelpError("E_VALIDATION", "progress must be a number", 422)
        if not pct.is_finite() or pct < 0 or pct > 100:
            raise KelpError("E_VALIDATION", "progress must be within 0..100", 422)
        return int((Decimal(amount) * pct / Decimal(100)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    raise KelpError("E_VALIDATION", "unknown obligation method", 422)


class RecognitionService:
    def __init__(self, contracts):
        self.contracts = contracts
        self._records: dict[tuple[str, str], list[dict]] = {}

    def recognize(self, entity_id, contract_id, period: str, evidence: dict, closed_check=None) -> dict:
        _validate_period(period)
        if not isinstance(evidence, dict):
            raise KelpError("E_VALIDATION", "evidence must be an object", 422)
        if closed_check is not None and closed_check(entity_id, period):
            raise KelpError("E_LOCKED", "period is locked", 423)
        key = (entity_id, contract_id)
        records = self._records.setdefault(key, [])
        if records:
            last = records[-1]
            if period < last["period"]:
                raise KelpError("E_VERSION", "recognition periods must arrive in order", 409)
            if period == last["period"]:
                same_evidence = json.dumps(evidence, sort_keys=True, default=str) == json.dumps(last["evidence"], sort_keys=True, default=str)
                if same_evidence:
                    return copy.deepcopy(last)
                raise KelpError("E_VERSION", "period already recognised with different evidence", 409)
        _, end = _period_bounds(period)
        version = self.contracts.version_at(entity_id, contract_id, end.isoformat())
        detail = self.contracts.allocation_detail(entity_id, contract_id, end.isoformat())
        allocation = detail["amounts"]
        prior = copy.deepcopy(records[-1]["cumulative"]) if records else {}
        methods = {o.obligation_id: o.method for o in version.obligations}
        oids = sorted(set(prior) | set(allocation) | set(methods))
        entries = {}
        cumulative = {}
        for oid in oids:
            if oid in methods:
                target = _target_cumulative(allocation.get(oid, 0), methods[oid], evidence.get(oid, {}), end)
            else:
                target = 0
            prev = prior.get(oid, 0)
            entries[oid] = target - prev
            cumulative[oid] = target
        result = {
            "period": period,
            "version": version.version,
            "allocation": allocation,
            "entries": entries,
            "cumulative": cumulative,
            "net": sum(entries.values()),
            "evidence": copy.deepcopy(evidence),
        }
        records.append(copy.deepcopy(result))
        return result

    def records(self, entity_id, contract_id) -> list[dict]:
        return copy.deepcopy(self._records.get((entity_id, contract_id), []))

    def recognized_by_period(self, entity_id, contract_id) -> dict[str, int]:
        return {r["period"]: r["net"] for r in self._records.get((entity_id, contract_id), [])}


def rollforward(begin: int, billed: int, recognized: int, fx_adjustment: int = 0) -> dict:
    for label, value in (("begin", begin), ("billed", billed), ("recognized", recognized), ("fx_adjustment", fx_adjustment)):
        _require_int(value, label)
    end = begin + billed - recognized + fx_adjustment
    if end < 0:
        raise KelpError("E_NEGATIVE_DEFERRED", "deferred revenue cannot be negative", 422)
    return {
        "begin": begin,
        "billed": billed,
        "recognized": recognized,
        "fx_adjustment": fx_adjustment,
        "end": end,
        "balanced": end == begin + billed - recognized + fx_adjustment,
    }


class VariableConsideration:
    def __init__(self):
        self._ranges: dict[str, tuple[int, int]] = {}

    def set_range(self, arrangement_id: str, approved_min: int, approved_max: int) -> dict:
        if not isinstance(arrangement_id, str) or not arrangement_id.strip():
            raise KelpError("E_VALIDATION", "arrangement_id is required", 422)
        _require_int(approved_min, "approved_min")
        _require_int(approved_max, "approved_max")
        if approved_min < 0 or approved_max < approved_min:
            raise KelpError("E_VALIDATION", "invalid approved range", 422)
        self._ranges[arrangement_id] = (approved_min, approved_max)
        return {"arrangement_id": arrangement_id, "approved_min": approved_min, "approved_max": approved_max}

    def estimate(self, arrangement_id: str, estimate: int) -> int:
        bounds = self._ranges.get(arrangement_id)
        if bounds is None:
            raise KelpError("E_NOT_FOUND", "arrangement not found", 404)
        _require_int(estimate, "estimate")
        if estimate < bounds[0] or estimate > bounds[1]:
            raise KelpError("E_LIMIT", "estimate outside the approved range", 422)
        return estimate

    def revise(self, arrangement_id: str, old: int, new: int, basis: str, remaining_periods: int) -> dict:
        old = self.estimate(arrangement_id, old)
        new = self.estimate(arrangement_id, new)
        if basis not in ("retrospective", "prospective"):
            raise KelpError("E_VALIDATION", "basis must be retrospective or prospective", 422)
        _require_int(remaining_periods, "remaining_periods")
        if remaining_periods < 1:
            raise KelpError("E_VALIDATION", "remaining_periods must be positive", 422)
        delta = new - old
        if basis == "retrospective":
            schedule = [delta] + [0] * (remaining_periods - 1)
            catch_up = delta
        else:
            q, r = divmod(delta, remaining_periods)
            schedule = [q] * (remaining_periods - 1) + [q + r]
            catch_up = 0
        return {
            "mode": basis,
            "catch_up": catch_up,
            "schedule": schedule,
            "total": delta,
            "remaining_periods": remaining_periods,
        }
