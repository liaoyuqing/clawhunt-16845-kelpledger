# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 KelpLedger benchmark contributors
"""Legacy export normalisation, dedupe, reconciliation and cutover (stub)."""


def parse_legacy_amount(raw) -> int:
    raise NotImplementedError


def dedupe_bills(rows: list[dict]) -> dict:
    raise NotImplementedError


def migrate(legacy: dict, dry_run: bool = False) -> dict:
    raise NotImplementedError


def legacy_write(mode: str = "read_only") -> None:
    raise NotImplementedError


class MigrationService:
    def parse_amount(self, raw) -> int:
        raise NotImplementedError

    def dedupe(self, rows: list[dict]) -> dict:
        raise NotImplementedError

    def migrate(self, legacy: dict, dry_run: bool = False) -> dict:
        raise NotImplementedError

    def legacy_write(self, mode: str = "read_only") -> None:
        raise NotImplementedError
