# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 KelpLedger benchmark contributors
"""Contract versions and transaction-price allocation."""
import copy
import re
from dataclasses import dataclass
from datetime import date

from .errors import KelpError

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _parse_date(value, label: str = "date") -> date:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        raise KelpError("E_VALIDATION", f"{label} must be YYYY-MM-DD", 422)
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise KelpError("E_VALIDATION", f"invalid {label}", 422)


def _nonempty(value, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise KelpError("E_VALIDATION", f"{label} is required", 422)
    return value


@dataclass(frozen=True)
class Obligation:
    obligation_id: str
    ssp: int
    method: str


@dataclass(frozen=True)
class ContractVersion:
    entity_id: str
    contract_id: str
    customer_id: str
    version: int
    effective_date: str
    transaction_price: int
    currency: str
    obligations: tuple[Obligation, ...]


def _coerce_obligations(obligations) -> tuple[Obligation, ...]:
    if not isinstance(obligations, (list, tuple)) or not obligations:
        raise KelpError("E_VALIDATION", "obligations must be non-empty", 422)
    out = []
    seen = set()
    for item in obligations:
        if isinstance(item, Obligation):
            oid, ssp, method = item.obligation_id, item.ssp, item.method
        elif isinstance(item, dict):
            oid, ssp, method = item.get("obligation_id"), item.get("ssp"), item.get("method")
        else:
            raise KelpError("E_VALIDATION", "obligation must be Obligation or object", 422)
        if not isinstance(oid, str) or not oid.strip():
            raise KelpError("E_VALIDATION", "obligation_id is required", 422)
        if oid in seen:
            raise KelpError("E_VALIDATION", "duplicate obligation_id", 422)
        if isinstance(ssp, bool) or not isinstance(ssp, int) or ssp <= 0:
            raise KelpError("E_VALIDATION", "ssp must be a positive integer", 422)
        if method not in ("point", "progress"):
            raise KelpError("E_VALIDATION", "method must be point or progress", 422)
        seen.add(oid)
        out.append(Obligation(oid, ssp, method))
    return tuple(out)


def _validate_price(transaction_price) -> int:
    if isinstance(transaction_price, bool) or not isinstance(transaction_price, int) or transaction_price < 0:
        raise KelpError("E_VALIDATION", "transaction_price must be a non-negative integer", 422)
    return transaction_price


class ContractService:
    def __init__(self):
        self._versions: dict[tuple[str, str], list[ContractVersion]] = {}

    @staticmethod
    def _snapshot(cv: ContractVersion) -> dict:
        return {
            "entity_id": cv.entity_id,
            "contract_id": cv.contract_id,
            "customer_id": cv.customer_id,
            "version": cv.version,
            "effective_date": cv.effective_date,
            "transaction_price": cv.transaction_price,
            "currency": cv.currency,
            "obligations": [
                {"obligation_id": o.obligation_id, "ssp": o.ssp, "method": o.method} for o in cv.obligations
            ],
        }

    def register(self, entity_id, contract_id, customer_id, currency, transaction_price: int, obligations, effective_date: str) -> dict:
        _nonempty(entity_id, "entity_id")
        _nonempty(contract_id, "contract_id")
        _nonempty(customer_id, "customer_id")
        _nonempty(currency, "currency")
        _parse_date(effective_date, "effective_date")
        price = _validate_price(transaction_price)
        obs = _coerce_obligations(obligations)
        key = (entity_id, contract_id)
        if key in self._versions:
            raise KelpError("E_VERSION", "contract already registered", 409)
        cv = ContractVersion(entity_id, contract_id, customer_id, 1, effective_date, price, currency, obs)
        self._versions[key] = [cv]
        return self._snapshot(cv)

    def amend(self, entity_id, contract_id, effective_date: str, transaction_price: int, obligations) -> dict:
        key = (entity_id, contract_id)
        versions = self._versions.get(key)
        if not versions:
            raise KelpError("E_NOT_FOUND", "contract not found", 404)
        _parse_date(effective_date, "effective_date")
        price = _validate_price(transaction_price)
        obs = _coerce_obligations(obligations)
        last = versions[-1]
        if effective_date <= last.effective_date:
            raise KelpError("E_VALIDATION", "effective_date must follow the previous version", 422)
        cv = ContractVersion(entity_id, contract_id, last.customer_id, last.version + 1, effective_date, price, last.currency, obs)
        versions.append(cv)
        return self._snapshot(cv)

    def version_at(self, entity_id, contract_id, as_of: str) -> ContractVersion:
        _parse_date(as_of, "as_of")
        versions = self._versions.get((entity_id, contract_id))
        if not versions:
            raise KelpError("E_NOT_FOUND", "contract not found", 404)
        eligible = [v for v in versions if v.effective_date <= as_of]
        if not eligible:
            raise KelpError("E_NOT_FOUND", "no contract version effective", 404)
        return eligible[-1]

    def allocation_detail(self, entity_id, contract_id, as_of: str) -> dict:
        cv = self.version_at(entity_id, contract_id, as_of)
        total_ssp = sum(o.ssp for o in cv.obligations)
        floors = {o.obligation_id: cv.transaction_price * o.ssp // total_ssp for o in cv.obligations}
        residual = cv.transaction_price - sum(floors.values())
        residual_to = None
        amounts = {o.obligation_id: floors[o.obligation_id] for o in cv.obligations}
        if residual:
            residual_to = sorted(cv.obligations, key=lambda o: (-floors[o.obligation_id], o.obligation_id))[0].obligation_id
            amounts[residual_to] += residual
        return {
            "version": cv.version,
            "effective_date": cv.effective_date,
            "amounts": copy.deepcopy(amounts),
            "residual": residual,
            "residual_to": residual_to,
        }

    def allocate(self, entity_id, contract_id, as_of: str) -> dict[str, int]:
        return self.allocation_detail(entity_id, contract_id, as_of)["amounts"]
