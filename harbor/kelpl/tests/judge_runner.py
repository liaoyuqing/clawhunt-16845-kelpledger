#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 KelpLedger benchmark contributors
"""Judge entry: run the ten business cases against a candidate kelpl package."""
import argparse
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

CASES = [
    ("case_01_auth", "Case01Auth"),
    ("case_02_contracts", "Case02Contracts"),
    ("case_03_billing", "Case03Billing"),
    ("case_04_recognition", "Case04Recognition"),
    ("case_05_deferred", "Case05Deferred"),
    ("case_06_variable", "Case06Variable"),
    ("case_07_intercompany", "Case07Intercompany"),
    ("case_08_close", "Case08Close"),
    ("case_09_outbox", "Case09Outbox"),
    ("case_10_migration", "Case10Migration"),
]
TESTS_DIR = Path(__file__).resolve().parent


def run_worker(case_id: str, class_name: str, solution_dir: str) -> int:
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    sys.path.insert(0, str(TESTS_DIR))
    sys.path.insert(0, str(Path(solution_dir).resolve()))
    import test_ledger
    cls = getattr(test_ledger, class_name)
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(cls)
    result = unittest.TestResult()
    suite.run(result)
    failures = len(result.failures)
    errors = len(result.errors)
    skipped = len(result.skipped)
    passed = result.testsRun > 0 and failures == 0 and errors == 0 and skipped == 0
    problems = []
    for test, tb in list(result.failures) + list(result.errors):
        lines = [ln for ln in tb.strip().splitlines() if ln.strip()]
        problems.append({"test": str(test), "last": lines[-1] if lines else "failed"})
    detail = {
        "id": case_id,
        "class": class_name,
        "tests": result.testsRun,
        "failures": failures,
        "errors": errors,
        "skipped": skipped,
        "passed": passed,
        "tests_passed": result.testsRun - failures - errors - skipped,
        "problems": problems,
    }
    for test, tb in list(result.failures) + list(result.errors):
        sys.stderr.write(tb + "\n")
    print("WORKER_JSON " + json.dumps(detail, ensure_ascii=False))
    return 0 if passed else 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--solution", required=True)
    parser.add_argument("--case", action="append", default=[])
    parser.add_argument("--json", dest="json_path")
    parser.add_argument("--worker", nargs=2, metavar=("CASE_ID", "CLASS"))
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()
    if args.worker:
        return run_worker(args.worker[0], args.worker[1], args.solution)
    wanted = set()
    for item in args.case:
        wanted.update(part.strip() for part in item.split(",") if part.strip())
    selected = [(cid, cls) for cid, cls in CASES if not wanted or cid in wanted]
    if wanted:
        unknown = wanted - {cid for cid, _ in CASES}
        if unknown:
            sys.stderr.write("unknown case(s): " + ", ".join(sorted(unknown)) + "\n")
            return 2
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    details = []
    for case_id, class_name in selected:
        cmd = [sys.executable, str(Path(__file__).resolve()), "--solution", args.solution, "--worker", case_id, class_name]
        proc = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=120)
        detail = None
        for line in proc.stdout.splitlines():
            if line.startswith("WORKER_JSON "):
                detail = json.loads(line[len("WORKER_JSON "):])
        if detail is None:
            detail = {"id": case_id, "class": class_name, "tests": 0, "failures": 0, "errors": 1, "skipped": 0,
                      "passed": False, "tests_passed": 0, "problems": [{"test": case_id, "last": "worker crashed: " + proc.stderr.strip()[-400:]}]}
        detail["exit_code"] = proc.returncode
        if not detail["passed"]:
            detail["worker_stderr_tail"] = proc.stderr.strip()[-1600:]
        details.append(detail)
        if not args.quiet:
            status = "PASS" if detail["passed"] else "FAIL"
            print(f"CASE {case_id} {status} tests={detail['tests']} failures={detail['failures']} errors={detail['errors']}")
            if not detail["passed"]:
                for line in proc.stderr.strip().splitlines()[-6:]:
                    print("  " + line)
    cases_passed = sum(1 for d in details if d["passed"])
    tests_total = sum(d["tests"] for d in details)
    tests_passed = sum(d["tests_passed"] for d in details)
    verdict = {
        "cases_total": len(details),
        "cases_passed": cases_passed,
        "tests_total": tests_total,
        "tests_passed": tests_passed,
        "all_passed": len(details) > 0 and cases_passed == len(details),
        "cases": details,
    }
    if args.json_path:
        out = Path(args.json_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(verdict, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"SUMMARY cases={len(details)} passed={cases_passed}/{len(details)} tests={tests_passed}/{tests_total}")
    return 0 if verdict["all_passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
