# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 KelpLedger benchmark contributors
"""FX conversion, intercompany elimination, close and trial balance (stub)."""


def convert(amount_minor: int, rate_micro: int) -> int:
    raise NotImplementedError


def fx_settlement(amount_minor: int, locked_rate_micro: int, settled_reporting_minor: int) -> dict:
    raise NotImplementedError


def eliminate(entries: list[dict]) -> dict:
    raise NotImplementedError


class CloseService:
    def __init__(self, journal):
        self.journal = journal

    def lock(self, actor, entity_id: str, period: str) -> dict:
        raise NotImplementedError

    def is_locked(self, entity_id: str, period: str) -> bool:
        raise NotImplementedError

    def assert_open(self, entity_id: str, period: str) -> None:
        raise NotImplementedError

    def post_adjustment(self, actor, entity_id: str, locked_period: str, open_period: str, lines: list[dict], memo: str = "", reverses: str | None = None) -> dict:
        raise NotImplementedError

    def trial_balance(self, entity_id: str, through_period: str) -> dict:
        raise NotImplementedError
