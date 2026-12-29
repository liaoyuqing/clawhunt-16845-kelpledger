# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 KelpLedger benchmark contributors
"""Loader for the 34 single-point mutation definitions."""
import json
from pathlib import Path

MUTATIONS = json.loads((Path(__file__).resolve().parent / "mutations.json").read_text(encoding="utf-8"))
