# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 KelpLedger benchmark contributors
"""Shared error type for the KelpLedger kernel."""


class KelpError(Exception):
    """Domain error carrying a stable code and HTTP-like status."""

    def __init__(self, code: str, message: str = "", http: int = 400):
        super().__init__(f"{code}: {message}" if message else code)
        self.code = code
        self.message = message
        self.http = http
