# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 KelpLedger benchmark contributors
"""Revenue recognition, deferred rollforward and variable consideration (stub)."""


def utc_period(timestamp: str) -> str:
    raise NotImplementedError


def rollforward(begin: int, billed: int, recognized: int, fx_adjustment: int = 0) -> dict:
    raise NotImplementedError


class RecognitionService:
    def __init__(self, contracts):
        self.contracts = contracts

    def recognize(self, entity_id, contract_id, period: str, evidence: dict, closed_check=None) -> dict:
        raise NotImplementedError

    def records(self, entity_id, contract_id) -> list[dict]:
        raise NotImplementedError

    def recognized_by_period(self, entity_id, contract_id) -> dict[str, int]:
        raise NotImplementedError


class VariableConsideration:
    def set_range(self, arrangement_id: str, approved_min: int, approved_max: int) -> dict:
        raise NotImplementedError

    def estimate(self, arrangement_id: str, estimate: int) -> int:
        raise NotImplementedError

    def revise(self, arrangement_id: str, old: int, new: int, basis: str, remaining_periods: int) -> dict:
        raise NotImplementedError
