#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 KelpLedger benchmark contributors
"""Deterministic synthetic dataset for the KelpLedger benchmark (seed=16845)."""
import argparse
import hashlib
import json
import random
from pathlib import Path

DEFAULT_SEED = 16845


def canonical(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2) + "\n"


def build(seed: int = DEFAULT_SEED) -> dict:
    rng = random.Random(seed)
    entities = [
        {"entity_id": "E1", "legal_name": "Kelp Alpha Synthetic Ltd (fictional)", "currency": "USD", "reporting_currency": "USD"},
        {"entity_id": "E2", "legal_name": "Kelp Beta Synthetic GmbH (fictional)", "currency": "EUR", "reporting_currency": "EUR"},
        {"entity_id": "E3", "legal_name": "Kelp Gamma Synthetic Inc (fictional)", "currency": "USD", "reporting_currency": "USD"},
    ]
    roles = ["maker", "reviewer", "poster", "closer", "viewer"]
    principals = []
    for entity in entities:
        eid = entity["entity_id"].lower()
        principals.append({"actor_id": f"{eid}-maker", "entity_id": entity["entity_id"], "roles": ["maker"]})
        principals.append({"actor_id": f"{eid}-reviewer", "entity_id": entity["entity_id"], "roles": ["reviewer"]})
        principals.append({"actor_id": f"{eid}-poster", "entity_id": entity["entity_id"], "roles": ["poster"]})
        principals.append({"actor_id": f"{eid}-closer", "entity_id": entity["entity_id"], "roles": ["closer"]})
    specs = [
        ("KELP-C-001", "CUST-SYN-001", "E1", "USD", 1200000, [("O1", 300000, "point"), ("O2", 700000, "progress")], "2024-01-01"),
        ("KELP-C-002", "CUST-SYN-002", "E1", "USD", 960000, [("O1", 200000, "progress"), ("O2", 200000, "progress"), ("O3", 400000, "point")], "2024-01-01"),
        ("KELP-C-003", "CUST-SYN-003", "E2", "EUR", 480000, [("O1", 240000, "progress"), ("O2", 240000, "progress")], "2024-01-01"),
        ("KELP-C-004", "CUST-SYN-004", "E1", "USD", 720000, [("O1", 180000, "point"), ("O2", 270000, "progress"), ("O3", 270000, "progress")], "2024-02-01"),
    ]
    contracts = []
    for cid, cust, entity, currency, price, obs, eff in specs:
        contracts.append({
            "contract_id": cid, "customer_id": cust, "entity_id": entity, "currency": currency,
            "transaction_price": price, "effective_date": eff,
            "obligations": [{"obligation_id": o, "ssp": s, "method": m} for o, s, m in obs],
        })
    invoice_specs = [
        ("INV-1001", "KELP-C-001", "2024-01-15", "2024-03-14", 2500, "2024-01-15"),
        ("INV-1002", "KELP-C-002", "2024-01-01", "2024-01-31", 1800, "2024-01-01"),
        ("INV-1003", "KELP-C-003", "2024-01-20", "2024-02-19", 2100, "2024-01-20"),
        ("INV-1004", "KELP-C-004", "2024-02-01", "2024-02-29", 1400, "2024-02-01"),
        ("INV-1005", "KELP-C-001", "2024-02-01", "2024-02-29", 2500, "2024-02-01"),
        ("INV-1006", "KELP-C-002", "2024-02-01", "2024-02-29", 1800, "2024-02-01"),
    ]
    invoices = []
    for bill_id, contract_id, start, end, rate, issued in invoice_specs:
        # deterministic jitter keeps the data non-trivial while replayable
        rate = rate + rng.randrange(0, 3) * 100
        entity = next(c["entity_id"] for c in contracts if c["contract_id"] == contract_id)
        currency = next(c["currency"] for c in contracts if c["contract_id"] == contract_id)
        invoices.append({"bill_id": bill_id, "contract_id": contract_id, "entity_id": entity, "service_start": start,
                         "service_end": end, "daily_rate": rate, "issued_on": issued, "currency": currency})
    legacy_bills = [
        {"bill_id": "SQL-1001", "entity": " E1 ", "contract_id": "KELP-C-001", "period": "2024-01", "amount_nvarchar": "1,234.50", "currency": "USD", "batch": "BATCH-001", "status": "posted"},
        {"bill_id": "SQL-1002", "entity": "E1", "contract_id": "KELP-C-001", "period": "2024-01", "amount_nvarchar": "900.50", "currency": "USD", "batch": "BATCH-001", "status": "posted"},
        {"bill_id": "SQL-1003", "entity": "E1", "contract_id": "KELP-C-002", "period": "2024-01", "amount_nvarchar": "250.00", "currency": "USD", "batch": "BATCH-001", "status": "posted"},
        {"bill_id": "SQL-1001", "entity": "E1", "contract_id": "KELP-C-001", "period": "2024-01", "amount_nvarchar": "1234.5", "currency": "USD", "batch": "BATCH-001", "status": "posted"},
        {"bill_id": "SQL-1004", "entity": "E1", "contract_id": "KELP-C-002", "period": "2024-01", "amount_nvarchar": "300.00", "currency": "USD", "batch": "BATCH-INFLIGHT", "status": "posted"},
        {"bill_id": "SQL-1005", "entity": "E1", "contract_id": "KELP-C-002", "period": "2024-01", "amount_nvarchar": "100.00", "currency": "USD", "batch": "BATCH-001", "status": "pending"},
        {"bill_id": "SQL-1006", "entity": "E1", "contract_id": "KELP-C-001", "period": "2024-02", "amount_nvarchar": "300.00", "currency": "USD", "batch": "BATCH-001", "status": "posted"},
        {"bill_id": "SQL-2001", "entity": "E2", "contract_id": "KELP-C-003", "period": "2024-01", "amount_nvarchar": "1,000.00", "currency": "EUR", "batch": "BATCH-001", "status": "posted"},
    ]
    legacy_export = {
        "source": "synthetic SQL Server 2016 / SSIS nightly export (fictional)",
        "bills": legacy_bills,
        "inflight_batches": ["BATCH-INFLIGHT"],
        "trial_balances": {
            "E1|2024-01": {"receivable_debit": 238500, "revenue_credit": 238500},
            "E1|2024-02": {"receivable_debit": 30000, "revenue_credit": 30000},
            "E2|2024-01": {"receivable_debit": 100000, "revenue_credit": 100000},
        },
    }
    return {
        "meta": {
            "_synthetic": True,
            "seed": seed,
            "generator": "kelpl-seedgen-v1",
            "license": "Apache-2.0",
            "notice": "All entities, customers, contracts, bills, rates and balances are fictional and generated.",
        },
        "entities": entities,
        "principals": principals,
        "contracts": contracts,
        "invoices": invoices,
        "fx_rates": {"EUR_USD": 1085000, "GBP_USD": 1272500, "EUR_EUR": 1000000},
        "variable_ranges": {"VC-SYN-001": {"approved_min": 50000, "approved_max": 150000, "estimate": 100000}},
        "legacy_export": legacy_export,
    }


def seeded_bytes(seed: int = DEFAULT_SEED) -> bytes:
    return canonical(build(seed)).encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--out", default=str(Path(__file__).resolve().parent / "data" / "seed.json"))
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    payload = seeded_bytes(args.seed)
    out = Path(args.out)
    if args.check:
        ok = out.exists() and out.read_bytes() == payload
        print(json.dumps({"seed": args.seed, "replay_equal": ok, "sha256": sha256_hex(payload)}))
        return 0 if ok else 1
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(payload)
    print(json.dumps({"written": str(out), "bytes": len(payload), "sha256": sha256_hex(payload), "seed": args.seed}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
